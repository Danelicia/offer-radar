from __future__ import annotations

import hashlib
import json
import logging
import re
import time
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func

from bot.config import Settings, ad_library_keyword_url, get_time_window_mode, iso_now, now_br, today_str
from bot.db import (
    ExecutionRunRow,
    KeywordRow,
    OfferRow,
    OfferSnapshotRow,
    compute_offer_key,
    create_session_factory,
    normalize_url,
)
from bot.discord_notifier import DiscordNotifier
from bot.meta_collector import MetaAdLibraryCollector
from bot.page_inspector import inspect_landing_page
from bot import ai_review
from bot.scorer import infer_niche_and_pivots, score_and_classify_offer

logger = logging.getLogger("offer_radar.worker")


def day_index(first_iso: str, at_iso: str) -> int:
    """Quantos períodos COMPLETOS de 24h se passaram desde a 1ª captura (data do calendário não conta)."""
    delta = datetime.fromisoformat(at_iso) - datetime.fromisoformat(first_iso)
    return max(0, int(delta.total_seconds() // 86400))


def is_scaling(session, offer) -> bool:
    """Escalando de verdade: >=72h acompanhada, com captura nos 3 períodos de 24h, anúncios agora > 1º período e sem queda forte do pico."""
    snaps = (
        session.query(OfferSnapshotRow)
        .filter(OfferSnapshotRow.offer_id == offer.id)
        .order_by(OfferSnapshotRow.captured_at.asc())
        .all()
    )
    by_day: dict[int, int] = {}
    for sn in snaps:
        by_day[day_index(snaps[0].captured_at, sn.captured_at)] = sn.active_ads_count  # último valor de cada 24h
    days = sorted(by_day)
    if not days or days[-1] < 3 or len(days) < 4:
        return False
    series = [by_day[d] for d in days]
    first, last, peak = series[0], series[-1], max(series)
    return last > first and last >= 0.9 * peak



def apply_ai_memory(data: dict[str, Any], note: str | None) -> None:
    """A IA revisa cada oferta uma vez só; o veredito guardado vale em todas as reauditorias."""
    note = note or ""
    if "expert_real=True (alta); rosto_visivel=True" in note:
        data["has_real_expert_face"] = True
    if re.search(r"expert_real=\w+ \(alta\);[^|]*infoproduto=False", note):
        data["funnel_type"] = "physical"


def find_offer(session, page_id: str | None, offer_key: str):
    """Ficha já salva dessa página (não descartada primeiro, depois a mais antiga); sem page_id, usa a chave."""
    if page_id:
        row = (
            session.query(OfferRow)
            .filter(OfferRow.page_id == page_id)
            .order_by((OfferRow.category == "Descartada").asc(), OfferRow.id.asc())
            .first()
        )
        if row:
            return row
    return session.query(OfferRow).filter(OfferRow.offer_key == offer_key).first()


class OfferRadarWorker:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.session_factory = create_session_factory(settings)
        self.discord = DiscordNotifier(settings)

    def _pick_rotating_keywords(self, session, limit: int) -> list[KeywordRow]:
        rows = (
            session.query(KeywordRow)
            .filter(KeywordRow.active.is_(True))
            .order_by(
                KeywordRow.runs_count.asc(),
                func.coalesce(KeywordRow.last_used_at, "").asc(),
                KeywordRow.priority.asc(),
                KeywordRow.id.asc(),
            )
            .all()
        )
        picked: list[KeywordRow] = []
        used_families: set[str] = set()
        for r in rows:
            if len(picked) >= limit:
                break
            if r.niche_family not in used_families:
                picked.append(r)
                used_families.add(r.niche_family)
        for r in rows:
            if len(picked) >= limit:
                break
            if r not in picked:
                picked.append(r)
        now = iso_now()
        for r in picked:
            r.runs_count += 1
            r.last_used_at = now
        session.commit()
        return picked

    def _select_offers_to_monitor(self, session, limit: int) -> list[OfferRow]:
        today = today_str()
        six_h_ago = (now_br() - timedelta(hours=6)).isoformat(timespec="seconds")
        active_cats = (
            "Descoberta recente",
            "Em monitoramento",
            "Promissora",
            "Com indícios de escala",
            "Recomendada para teste",
        )
        rows = (
            session.query(OfferRow)
            .filter(
                OfferRow.category.in_(active_cats),
                OfferRow.monitoring_days_count <= OfferRow.monitoring_target_days,
                (OfferRow.last_checked_date < today) | (OfferRow.last_checked_at <= six_h_ago),
            )
            .order_by(OfferRow.last_checked_at.asc(), OfferRow.score_total.desc())
            .limit(limit)
            .all()
        )
        return rows

    def _upsert_and_notify(
        self,
        session,
        run: ExecutionRunRow,
        audit: dict[str, Any],
        lp_info: dict[str, Any],
        discovered_keyword: str | None,
        fallback_family: str,
        keyword_card_ads: int = 0,
    ) -> OfferRow:
        win = get_time_window_mode()
        adv_name = audit["advertiser_name"]
        page_id = audit.get("page_id")
        sales_url = lp_info.get("normalized_url") or audit.get("sales_page_url") or ""
        norm_sales = normalize_url(sales_url)
        okey = compute_offer_key(adv_name, page_id, norm_sales)

        # Uma ficha por página do anunciante: o volume de anúncios é medido na página inteira, e o
        # link principal muda com o tempo (antes isso criava ficha duplicada e congelava o histórico).
        existing = find_offer(session, page_id, okey)

        prev_snaps: list[OfferSnapshotRow] = []
        if existing:
            prev_snaps = (
                session.query(OfferSnapshotRow)
                .filter(OfferSnapshotRow.offer_id == existing.id)
                .order_by(OfferSnapshotRow.id.asc())
                .all()
            )

        p_front = lp_info.get("price_front")
        p_prem = lp_info.get("price_premium")
        if p_front and p_prem:
            p_disp = f"Básico R$ {p_front:.2f} | Completo R$ {p_prem:.2f}"
        elif p_front:
            p_disp = f"R$ {p_front:.2f}"
        elif existing and existing.price_display:
            p_disp = existing.price_display
        else:
            p_disp = "Low Ticket (verificar na LP)"

        title_guess = (
            lp_info.get("title")
            or (lp_info.get("h1_list") or [""])[0]
            or audit.get("sample_headline")
            or f"Oferta {adv_name}"
        )
        offer_name = title_guess[:240].strip()

        blob = f"{offer_name} {audit.get('sample_copy', '')} {discovered_keyword or ''}"
        niche_label, pivots_4_6 = infer_niche_and_pivots(blob, fallback_family)

        merged_data = {
            "has_real_expert_face": audit.get("has_real_expert_face", False),
            "funnel_type": lp_info.get("funnel_type", "landing_page"),
            "price_front": p_front if p_front is not None else (existing.price_front if existing else None),
            "price_premium": p_prem if p_prem is not None else (existing.price_premium if existing else None),
            "active_ads_count": audit["active_ads_count"],
            "days_running": audit["days_running"],
            "newest_ad_start_date": audit.get("newest_ad_start_date"),
            "video_ads_count": audit.get("video_ads_count", 0),
            "image_ads_count": audit.get("image_ads_count", 0),
            "has_two_plans": lp_info.get("has_two_plans", False),
            "has_mockup": lp_info.get("has_mockup", False),
            "has_vsl": lp_info.get("has_vsl", False),
            "has_testimonials": lp_info.get("has_testimonials", False),
            "has_visual_bonuses": lp_info.get("has_visual_bonuses", False),
            "checkout_platform": lp_info.get("checkout_platform", "desconhecido"),
            "competitors": [],
        }

        # Períodos de 24h já observados (o atual incluso): 1 = primeiro dia, 4 = completou 3 dias.
        if existing:
            apply_ai_memory(merged_data, existing.risks_note)
        first_at = prev_snaps[0].captured_at if prev_snaps else iso_now()
        days_completed = day_index(first_at, iso_now())
        day_keys = {day_index(first_at, s.captured_at) for s in prev_snaps} | {days_completed}
        first_ads = prev_snaps[0].active_ads_count if prev_snaps else None
        prev_ads = prev_snaps[-1].active_ads_count if prev_snaps else None

        score_total, breakdown, category, reason = score_and_classify_offer(
            merged_data, day_keys, first_ads, prev_ads, win["is_night_pause_window"]
        )

        # Segunda opinião da IA (Gemini grátis) só quando a oferta já parece boa e ainda não foi revisada.
        ai_note = ""
        already = bool(existing and "rosto_visivel" in (existing.risks_note or ""))
        if ai_review.is_enabled() and not already and category != "Descartada" and score_total >= ai_review.MIN_SCORE_FOR_AI:
            rev = ai_review.review_offer({
                "anunciante": adv_name,
                "curtidas_pagina": audit.get("page_like_count"),
                "titulo_pagina_vendas": lp_info.get("title"),
                "titulo_anuncio": audit.get("sample_headline"),
                "texto_anuncio": audit.get("sample_copy"),
                "nicho_do_sistema": niche_label,
                "nota": score_total,
                "profile_pic_url": audit.get("profile_pic_url"),
                "creative_img_url": audit.get("creative_img_url"),
            })
            if rev:
                ai_note = f"[IA] expert_real={rev.get('expert_real')} ({rev.get('confianca')}); rosto_visivel={rev.get('rosto_visivel')} ({rev.get('tipo_imagem')}); infoproduto={rev.get('infoproduto_digital')}; nicho: {rev.get('nicho')}; {rev.get('motivo')}"
                # Regras do Guilherme aplicadas com a visão da IA: expert com rosto = descarte; não-infoproduto = descarte.
                changed = False
                if rev.get("expert_real") is True and rev.get("confianca") == "alta" and rev.get("rosto_visivel") is True and not merged_data["has_real_expert_face"]:
                    merged_data["has_real_expert_face"] = True
                    changed = True
                if rev.get("infoproduto_digital") is False and rev.get("confianca") == "alta":
                    merged_data["funnel_type"] = "physical"
                    changed = True
                if changed:
                    score_total, breakdown, category, reason = score_and_classify_offer(
                        merged_data, day_keys, first_ads, prev_ads, win["is_night_pause_window"]
                    )

        now = iso_now()
        today = today_str()
        kw_for_url = discovered_keyword or (existing.discovered_keyword if existing else niche_label)
        niche_url = ad_library_keyword_url(kw_for_url)

        cur_ids = set(audit.get("ad_archive_ids") or [])
        new_ads_pub = 0
        deact_ads = 0
        net_delta = 0
        page_changes = "Captura inicial."

        if existing and prev_snaps:
            last_s = prev_snaps[-1]
            net_delta = audit["active_ads_count"] - last_s.active_ads_count
            prev_ids = set(json.loads(last_s.ad_archive_ids_json or "[]"))
            if cur_ids and prev_ids:
                new_ads_pub = len(cur_ids - prev_ids)
                deact_ads = len(prev_ids - cur_ids)
            else:
                new_ads_pub = max(0, net_delta)
                deact_ads = max(0, -net_delta)

            new_hash = lp_info.get("page_hash") or ""
            if new_hash and existing.latest_page_hash and new_hash != existing.latest_page_hash:
                page_changes = "Alteração detectada na copy/estrutura da página de vendas."
            else:
                page_changes = "Sem mudanças na página."

        if existing:
            existing.offer_name = offer_name or existing.offer_name
            existing.advertiser_name = adv_name
            existing.ad_library_url = audit["ad_library_url"]
            if sales_url:
                existing.sales_page_url = sales_url
                existing.normalized_sales_url = norm_sales
            if lp_info.get("checkout_platform") and lp_info["checkout_platform"] != "desconhecido":
                existing.checkout_platform = lp_info["checkout_platform"]
            existing.funnel_type = merged_data["funnel_type"]
            existing.has_real_expert_face = bool(merged_data["has_real_expert_face"])
            existing.page_like_count = int(audit.get("page_like_count") or 0)
            if p_front is not None:
                existing.price_front = p_front
            if p_prem is not None:
                existing.price_premium = p_prem
            existing.price_display = p_disp
            existing.active_ads_count = audit["active_ads_count"]
            existing.oldest_ad_start_date = audit.get("oldest_ad_start_date")
            existing.newest_ad_start_date = audit.get("newest_ad_start_date")
            existing.days_running = audit["days_running"]
            existing.video_ads_count = audit.get("video_ads_count", 0)
            existing.image_ads_count = audit.get("image_ads_count", 0)
            existing.sample_headline = audit.get("sample_headline") or existing.sample_headline
            existing.sample_copy = audit.get("sample_copy") or existing.sample_copy
            existing.has_mockup = bool(merged_data["has_mockup"])
            existing.has_vsl = bool(merged_data["has_vsl"])
            existing.has_testimonials = bool(merged_data["has_testimonials"])
            existing.has_visual_bonuses = bool(merged_data["has_visual_bonuses"])
            existing.has_two_plans = bool(merged_data["has_two_plans"])
            existing.has_upgrade_popup = bool(lp_info.get("has_upgrade_popup", existing.has_upgrade_popup))
            existing.differentiation_4_to_6 = existing.differentiation_4_to_6 or pivots_4_6
            existing.discard_or_sat_reason = reason
            existing.score_total = score_total
            existing.score_breakdown_json = json.dumps(breakdown, ensure_ascii=False)
            existing.category = category
            existing.last_checked_at = now
            existing.last_checked_date = today
            existing.monitoring_days_count = days_completed
            existing.snapshots_count = len(prev_snaps) + 1
            if lp_info.get("page_hash"):
                existing.latest_page_hash = lp_info["page_hash"]
            offer_obj = existing
            if ai_note:
                existing.risks_note = (existing.risks_note or "") + " | " + ai_note
            run.monitored_count += 1
        else:
            offer_obj = OfferRow(
                offer_key=okey,
                offer_name=offer_name,
                niche=niche_label,
                discovered_keyword=discovered_keyword,
                niche_library_url=niche_url,
                advertiser_name=adv_name,
                page_id=page_id,
                ad_library_url=audit["ad_library_url"],
                sales_page_url=sales_url or None,
                normalized_sales_url=norm_sales or None,
                checkout_platform=lp_info.get("checkout_platform") or "desconhecido",
                funnel_type=merged_data["funnel_type"],
                has_real_expert_face=bool(merged_data["has_real_expert_face"]),
                page_like_count=int(audit.get("page_like_count") or 0),
                price_front=p_front,
                price_premium=p_prem,
                price_display=p_disp,
                active_ads_count=audit["active_ads_count"],
                keyword_card_ads_count=keyword_card_ads,
                oldest_ad_start_date=audit.get("oldest_ad_start_date"),
                newest_ad_start_date=audit.get("newest_ad_start_date"),
                days_running=audit["days_running"],
                video_ads_count=audit.get("video_ads_count", 0),
                image_ads_count=audit.get("image_ads_count", 0),
                sample_headline=audit.get("sample_headline") or "",
                sample_copy=audit.get("sample_copy") or "",
                has_mockup=bool(merged_data["has_mockup"]),
                has_vsl=bool(merged_data["has_vsl"]),
                has_testimonials=bool(merged_data["has_testimonials"]),
                has_visual_bonuses=bool(merged_data["has_visual_bonuses"]),
                has_two_plans=bool(merged_data["has_two_plans"]),
                has_upgrade_popup=bool(lp_info.get("has_upgrade_popup", False)),
                competitors_json="[]",
                differentiation_4_to_6=pivots_4_6,
                risks_note="Nunca clonar literalmente; aplicar diferenciação de subnicho/ângulo e monitorar sustentação de 3 a 5 dias."
                + ((" | " + ai_note) if ai_note else ""),
                discard_or_sat_reason=reason,
                score_total=score_total,
                score_breakdown_json=json.dumps(breakdown, ensure_ascii=False),
                category=category,
                discovered_at=now,
                last_checked_at=now,
                last_checked_date=today,
                monitoring_days_count=0,
                monitoring_target_days=5,
                snapshots_count=1,
                latest_page_hash=lp_info.get("page_hash") or "",
            )
            session.add(offer_obj)
            session.flush()
            run.new_offers_count += 1

        snap = OfferSnapshotRow(
            offer_id=offer_obj.id,
            run_id=run.id,
            captured_at=now,
            captured_date=today,
            time_window_mode=win["mode"],
            active_ads_count=audit["active_ads_count"],
            new_ads_published=new_ads_pub,
            deactivated_ads=deact_ads,
            net_ads_delta=net_delta,
            video_ads_count=audit.get("video_ads_count", 0),
            image_ads_count=audit.get("image_ads_count", 0),
            days_running=audit["days_running"],
            price_display=p_disp,
            page_hash=lp_info.get("page_hash") or "",
            page_changes_note=page_changes,
            scale_signal_note=f"Categoria: {category} ({score_total}/100)",
            score_total=score_total,
            category=category,
            ad_archive_ids_json=json.dumps(sorted(cur_ids)),
        )
        session.add(snap)
        session.commit()

        # Disparos Discord sem duplicidade:
        # 1) #ofertas-encontradas: toda oferta válida (não Descartada) com >= min_ads_for_encontradas que ainda não foi enviada
        if (
            offer_obj.category != "Descartada"
            and offer_obj.active_ads_count >= self.settings.min_ads_for_encontradas
            and offer_obj.score_total >= self.settings.min_score_for_discord
            and not offer_obj.sent_encontradas_at
        ):
            if self.discord.send_oferta_encontrada(offer_obj):
                offer_obj.sent_encontradas_at = iso_now()
                run.discord_encontradas_sent += 1
                session.commit()

        # 2) #ofertas-validadas: SOMENTE após cumprir 3 a 5 dias de monitoramento real (monitoring_days_count >= min_days_for_validadas)
        if (
            offer_obj.monitoring_days_count >= self.settings.min_days_for_validadas
            and offer_obj.score_total >= self.settings.min_score_for_validadas
            and offer_obj.category in ("Com indícios de escala", "Recomendada para teste")
            and is_scaling(session, offer_obj)
        ):
            bucket = offer_obj.active_ads_count // 5
            fp = hashlib.sha256(
                f"{offer_obj.category}|b{bucket}|{offer_obj.price_display}|d{offer_obj.monitoring_days_count}".encode()
            ).hexdigest()[:16]
            if offer_obj.last_validadas_fp != fp:
                all_snaps = (
                    session.query(OfferSnapshotRow)
                    .filter(OfferSnapshotRow.offer_id == offer_obj.id)
                    .order_by(OfferSnapshotRow.id.asc())
                    .all()
                )
                if self.discord.send_oferta_validada(offer_obj, all_snaps):
                    offer_obj.last_validadas_fp = fp
                    offer_obj.last_validadas_at = iso_now()
                    run.discord_validadas_sent += 1
                    session.commit()

        return offer_obj

    async def run_cycle(self, run_type: str = "mining_30m") -> dict[str, Any]:
        win = get_time_window_mode()
        with self.session_factory() as session:
            # Recuperação automática de runs interrompidos
            stale = (
                session.query(ExecutionRunRow)
                .filter(ExecutionRunRow.status == "running")
                .order_by(ExecutionRunRow.id.desc())
                .first()
            )
            recovered_id = None
            if stale:
                recovered_id = stale.id
                stale.status = "interrupted_recovered"
                stale.finished_at = iso_now()
                session.commit()

            kws = self._pick_rotating_keywords(session, self.settings.keywords_per_cycle)
            monitors = self._select_offers_to_monitor(session, self.settings.max_monitors_per_cycle)

            run = ExecutionRunRow(
                run_type=run_type,
                started_at=iso_now(),
                status="running",
                time_window_mode=win["mode"],
                recovered_from_run_id=recovered_id,
                keywords_json=json.dumps([k.keyword for k in kws], ensure_ascii=False),
            )
            session.add(run)
            session.commit()

            audited_page_ids: set[str] = set()

            try:
                async with MetaAdLibraryCollector(headless=self.settings.headless) as collector:
                    # Fase 1: Monitoramento individual (3 a 5 dias consecutivos)
                    for m_offer in monitors:
                        if not m_offer.page_id:
                            continue
                        logger.info("[Monitoramento 3-5d] Reauditando %s (%s)...", m_offer.advertiser_name, m_offer.page_id)
                        audit = await collector.audit_advertiser_page(m_offer.page_id, m_offer.advertiser_name)
                        if not audit:
                            # Vai para o fim da fila, para não travar as vagas de monitoramento.
                            m_offer.last_checked_at = iso_now()
                            session.commit()
                            continue
                        audited_page_ids.add(m_offer.page_id)
                        lp_url = m_offer.sales_page_url or audit.get("sales_page_url") or ""
                        lp_info = await inspect_landing_page(lp_url, collector.context)
                        self._upsert_and_notify(
                            session,
                            run,
                            audit,
                            lp_info,
                            m_offer.discovered_keyword,
                            m_offer.niche,
                        )

                    # Fase 2: Mineração contínua rotativa
                    for kw_row in kws:
                        logger.info("[Mineração] Buscando '%s' (%s)...", kw_row.keyword, kw_row.niche_family)
                        candidates = await collector.search_keyword_candidates(
                            kw_row.keyword,
                            max_candidates=self.settings.max_candidates_per_keyword,
                        )
                        for cand in candidates:
                            pid = cand["page_id"]
                            if pid in audited_page_ids:
                                continue
                            audited_page_ids.add(pid)
                            audit = await collector.audit_advertiser_page(pid, cand["advertiser_name"])
                            if not audit:
                                continue
                            lp_url = audit.get("sales_page_url") or cand.get("sample_sales_url") or ""
                            lp_info = await inspect_landing_page(lp_url, collector.context)
                            offer_saved = self._upsert_and_notify(
                                session,
                                run,
                                audit,
                                lp_info,
                                kw_row.keyword,
                                kw_row.niche_family,
                                keyword_card_ads=cand["keyword_card_ads_count"],
                            )
                            if offer_saved.category != "Descartada":
                                kw_row.offers_found_count += 1
                                session.commit()

                    # Fase 3: Reenvio automático de ofertas já qualificadas caso o Webhook tenha acabado de ser configurado
                    self.flush_pending_discord(session, run)

                # Sem envio neste ciclo: manda um status curto para o canal de encontradas.
                if not run.discord_encontradas_sent and self.discord.has_encontradas_target():
                    best = (
                        session.query(OfferRow)
                        .join(OfferSnapshotRow, OfferSnapshotRow.offer_id == OfferRow.id)
                        .filter(OfferSnapshotRow.run_id == run.id, OfferRow.category != "Descartada")
                        .order_by(OfferRow.score_total.desc())
                        .first()
                    )
                    self.discord.send_cycle_status(
                        run.new_offers_count, run.monitored_count, best, self.settings.min_score_for_discord
                    )

                run.status = "completed"
                run.finished_at = iso_now()
                run.notes = f"OK | Keywords: {[k.keyword for k in kws]}"
                session.commit()
            except Exception as exc:
                logger.exception("Falha durante ciclo Offer Radar: %s", exc)
                run.status = "failed"
                run.finished_at = iso_now()
                run.notes = f"Erro: {exc}"
                session.commit()
                raise

            return {
                "run_id": run.id,
                "status": run.status,
                "time_window": win["mode"],
                "keywords": [k.keyword for k in kws],
                "new_offers": run.new_offers_count,
                "monitored": run.monitored_count,
                "discord_encontradas_sent": run.discord_encontradas_sent,
                "discord_validadas_sent": run.discord_validadas_sent,
            }

    def flush_pending_discord(self, session=None, run: ExecutionRunRow | None = None) -> dict[str, int]:
        own_session = session is None
        sess = self.session_factory() if own_session else session
        enc_sent = 0
        val_sent = 0
        try:
            if self.discord.has_encontradas_target():
                pending_enc = (
                    sess.query(OfferRow)
                    .filter(
                        OfferRow.category != "Descartada",
                        OfferRow.active_ads_count >= self.settings.min_ads_for_encontradas,
                        OfferRow.score_total >= self.settings.min_score_for_discord,
                        OfferRow.sent_encontradas_at.is_(None),
                    )
                    .order_by(OfferRow.score_total.desc())
                    .all()
                )
                for o in pending_enc:
                    if self.discord.send_oferta_encontrada(o):
                        o.sent_encontradas_at = iso_now()
                        enc_sent += 1
                        if run:
                            run.discord_encontradas_sent += 1
                        sess.commit()
                        time.sleep(0.9)

            if self.discord.has_validadas_target():
                pending_val = (
                    sess.query(OfferRow)
                    .filter(
                        OfferRow.monitoring_days_count >= self.settings.min_days_for_validadas,
                        OfferRow.score_total >= self.settings.min_score_for_validadas,
                        OfferRow.category.in_(("Com indícios de escala", "Recomendada para teste")),
                    )
                    .order_by(OfferRow.score_total.desc())
                    .all()
                )
                pending_val = [o for o in pending_val if is_scaling(sess, o)]
                for o in pending_val:
                    bucket = o.active_ads_count // 5
                    fp = hashlib.sha256(
                        f"{o.category}|b{bucket}|{o.price_display}|d{o.monitoring_days_count}".encode()
                    ).hexdigest()[:16]
                    if o.last_validadas_fp != fp:
                        snaps = (
                            sess.query(OfferSnapshotRow)
                            .filter(OfferSnapshotRow.offer_id == o.id)
                            .order_by(OfferSnapshotRow.id.asc())
                            .all()
                        )
                        if self.discord.send_oferta_validada(o, snaps):
                            o.last_validadas_fp = fp
                            o.last_validadas_at = iso_now()
                            val_sent += 1
                            if run:
                                run.discord_validadas_sent += 1
                            sess.commit()
                            time.sleep(0.9)
        finally:
            if own_session:
                sess.close()
        return {"encontradas_sent": enc_sent, "validadas_sent": val_sent}

    def send_daily_summary(self) -> bool:
        today = today_str()
        with self.session_factory() as session:
            # No canal #ofertas-validadas só entram ofertas que já cumpriram >= 3 dias de monitoramento
            top = (
                session.query(OfferRow)
                .filter(
                    OfferRow.monitoring_days_count >= self.settings.min_days_for_validadas,
                    OfferRow.score_total >= self.settings.min_score_for_validadas,
                    OfferRow.category.in_(("Com indícios de escala", "Recomendada para teste")),
                )
                .order_by(OfferRow.score_total.desc())
                .limit(30)
                .all()
            )
            top = [o for o in top if is_scaling(session, o)][:10]
            if not top:
                logger.info("Consolidado diário: nenhuma oferta completou os 3 a 5 dias de validação ainda; envio omitido em #ofertas-validadas.")
                return False
            runs_today = (
                session.query(ExecutionRunRow)
                .filter(ExecutionRunRow.started_at.like(f"{today}%"))
                .all()
            )
            total_offers = session.query(func.count(OfferRow.id)).scalar() or 0
            stats = {
                "date": today,
                "runs_today": len(runs_today),
                "new_today": sum(r.new_offers_count for r in runs_today),
                "monitored_today": sum(r.monitored_count for r in runs_today),
                "total_offers": total_offers,
            }
            return self.discord.send_daily_digest(top, stats)

    def get_status(self) -> dict[str, Any]:
        with self.session_factory() as session:
            cats = dict(
                session.query(OfferRow.category, func.count(OfferRow.id))
                .group_by(OfferRow.category)
                .all()
            )
            last_run = session.query(ExecutionRunRow).order_by(ExecutionRunRow.id.desc()).first()
            total_kws = session.query(func.count(KeywordRow.id)).scalar() or 0
            used_kws = session.query(func.count(KeywordRow.id)).filter(KeywordRow.runs_count > 0).scalar() or 0
            return {
                "service": "Offer Radar 24/7",
                "timestamp": iso_now(),
                "time_window": get_time_window_mode(),
                "discord_configured": {
                    "ofertas_encontradas": self.discord.has_encontradas_target(),
                    "ofertas_validadas": self.discord.has_validadas_target(),
                },
                "categories": cats,
                "keywords": {"total": total_kws, "rotated": used_kws},
                "last_run": {
                    "id": last_run.id,
                    "status": last_run.status,
                    "started_at": last_run.started_at,
                    "finished_at": last_run.finished_at,
                    "new_offers": last_run.new_offers_count,
                    "monitored": last_run.monitored_count,
                }
                if last_run
                else None,
            }
