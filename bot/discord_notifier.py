from __future__ import annotations

import json
import logging
import time
from pathlib import Path
from typing import Any

import requests

from bot.badge import fix_text, niche_name, render_badge, tier_for
from bot.config import BASE_DIR, Settings, ad_library_keyword_url, iso_now
from bot.db import OfferRow, OfferSnapshotRow

logger = logging.getLogger("offer_radar.discord")
OUTBOX_LOG = BASE_DIR / "data" / "discord_outbox.jsonl"

# Palavras que, achadas no texto da oferta, geram a hashtag de nicho (para buscar no Discord).
TAG_RULES: list[tuple[str, tuple[str, ...]]] = [
    ("#rendaextra", ("renda extra", "revenda", "revender", "plr", "ganhar dinheiro")),
    ("#dinamicas", ("dinâmica", "dinamica")),
    ("#moldes", ("molde", "gabarito", "vetor", "corte laser")),
    ("#pdfs", ("pdf", "apostila", "ebook", "e-book", "planilha", "pack", "kit")),
    ("#atividades", ("atividade", "pedag", "professor", "escolar", "bncc", "alfabetiza")),
    ("#receitas", ("receita", "sorvete", "confeitaria", "bolo", "doce", "marmita", "culin")),
    ("#artesanato", ("croch", "amigurumi", "bordado", "artesanato", "sabonete", "vela", "costura")),
    ("#nr_seguranca", ("nr 35", "nr-35", "nr35", "brigada", "cipa", "segurança do trabalho", "bombeiro", "primeiros socorros")),
    ("#concursos", ("concurso", "enem", "ibge", "prova", "resumo")),
    ("#religiao", ("bíblic", "biblic", "devocional", "catequese", "pregação", "célula", "igreja")),
    ("#pets", ("adestramento", "cães", "caes", "pet")),
    ("#saude_beleza", ("cílios", "cilios", "unha", "estética", "estetica", "maquiagem", "treino", "emagrec")),
    ("#musica", ("cifra", "partitura", "violão", "violao", "vocal", "canto")),
]


def niche_tags(offer: OfferRow) -> str:
    """Hashtags de nicho para busca no Discord, ex.: '#rendaextra #pdfs'."""
    blob = " ".join(
        str(x or "") for x in (offer.discovered_keyword, offer.offer_name, offer.niche, offer.sample_headline)
    ).lower()
    tags = [t for t, words in TAG_RULES if any(w in blob for w in words)]
    return " ".join(tags[:4]) if tags else "#lowticket"



def _clip(text: str | None, limit: int = 1000) -> str:
    s = (text or "-").strip()
    if not s:
        return "-"
    return s if len(s) <= limit else s[: limit - 3] + "..."


class DiscordNotifier:
    """
    Envia Embeds ricos para o servidor Discord (Recanto Seletto):
    - Canal #ofertas-encontradas
    - Canal #ofertas-validadas
    Suporta tanto Webhooks (recomendado, zero configuração de bot) quanto Bot Token + Channel ID.
    """

    def __init__(self, settings: Settings) -> None:
        self.s = settings

    def has_encontradas_target(self) -> bool:
        return bool(self.s.discord_webhook_encontradas or (self.s.discord_bot_token and self.s.discord_channel_encontradas_id))

    def has_validadas_target(self) -> bool:
        return bool(self.s.discord_webhook_validadas or (self.s.discord_bot_token and self.s.discord_channel_validadas_id))

    def _post_offer(self, channel_kind: str, offer: OfferRow, tags: str, embed: dict[str, Any]) -> bool:
        """Selo com nota e nicho em cima, detalhes embaixo, os dois na cor da nota."""
        niche = niche_name(offer)
        _, label, color, _, dot = tier_for(offer.score_total)
        embed["color"] = color
        payload: dict[str, Any] = {
            "username": "Offer Radar 24/7",
            "content": f"{dot} **{offer.score_total}/100 • {label} • {niche.upper()}**\n{tags}",
            "embeds": [embed],
        }
        image = None
        try:
            image = render_badge(offer.score_total, niche)
            payload["embeds"] = [{"color": color, "image": {"url": "attachment://selo.png"}}, embed]
        except Exception as exc:  # sem o selo a oferta ainda precisa chegar
            logger.warning("Não foi possível gerar o selo da nota: %s", exc)
        return self._post_payload(channel_kind, payload, image)

    def _post_payload(self, channel_kind: str, payload: dict[str, Any], image: bytes | None = None) -> bool:
        # Grava sempre no outbox local para auditoria/histórico
        OUTBOX_LOG.parent.mkdir(parents=True, exist_ok=True)
        with OUTBOX_LOG.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"ts": iso_now(), "channel": channel_kind, "payload": payload}, ensure_ascii=False) + "\n")

        webhook_url = (
            self.s.discord_webhook_encontradas if channel_kind == "encontradas" else self.s.discord_webhook_validadas
        )
        channel_id = (
            self.s.discord_channel_encontradas_id
            if channel_kind == "encontradas"
            else self.s.discord_channel_validadas_id
        )

        if webhook_url:
            url = webhook_url
            headers = {"Content-Type": "application/json"}
        elif self.s.discord_bot_token and channel_id:
            url = f"https://discord.com/api/v10/channels/{channel_id}/messages"
            headers = {
                "Authorization": f"Bot {self.s.discord_bot_token}",
                "Content-Type": "application/json",
            }
        else:
            logger.info("Webhook/Canal Discord '%s' ainda não configurado no .env (salvo em discord_outbox.jsonl).", channel_kind)
            return False

        for attempt in range(3):
            try:
                if image:
                    resp = requests.post(
                        url,
                        headers={k: v for k, v in headers.items() if k != "Content-Type"},
                        data={"payload_json": json.dumps(payload)},
                        files={"files[0]": ("selo.png", image, "image/png")},
                        timeout=30,
                    )
                else:
                    resp = requests.post(url, headers=headers, json=payload, timeout=15)
                if resp.status_code in (200, 201, 204):
                    return True
                if resp.status_code == 429:
                    retry_after = float(resp.json().get("retry_after", 2.0))
                    time.sleep(min(retry_after + 0.5, 10.0))
                    continue
                logger.error("Erro Discord (%s) HTTP %s: %s", channel_kind, resp.status_code, resp.text[:300])
                return False
            except Exception as exc:
                logger.warning("Falha de rede ao enviar Discord (%s) tentativa %d: %s", channel_kind, attempt + 1, exc)
                time.sleep(2.0)
        return False

    def send_oferta_encontrada(self, offer: OfferRow) -> bool:
        niche_url = offer.niche_library_url or ad_library_keyword_url(offer.discovered_keyword or offer.niche)
        lp_line = f"🛒 **[Abrir Site / Página de Vendas]({offer.sales_page_url})**" if offer.sales_page_url else "🛒 *Página de vendas não exposta*"
        links_block = (
            f"📢 **[Ver Oferta na Biblioteca da Meta ({offer.active_ads_count} Ads)]({offer.ad_library_url})**\n"
            f"{lp_line}\n"
            f"🧭 **[Ver Busca do Nicho na Biblioteca da Meta]({niche_url})**"
        )

        flags = []
        flags.append("✅ Mockup" if offer.has_mockup else "➖ S/ Mockup")
        flags.append("🎬 VSL" if offer.has_vsl else "🖼️ Sem VSL")
        flags.append("💎 2 Planos" if offer.has_two_plans else "1 Plano")
        if offer.has_upgrade_popup:
            flags.append("⚡ Pop-up Upgrade")
        if offer.has_visual_bonuses:
            flags.append("🎁 Bônus")
        if offer.has_testimonials:
            flags.append("💬 Depoimentos")

        if offer.category == "Saturada":
            title_prefix = "⚠️ Oferta Hiper-Escalada / Veterana"
            status_note = f"Score: **{offer.score_total}/100** | Status: **{offer.category}** *(usar p/ pivotar Subnicho 4º–6º)*"
        else:
            title_prefix = "🔎 Oferta Encontrada"
            status_note = f"Score: **{offer.score_total}/100** | Status: **{offer.category}** *(monitoramento 3–5 dias iniciado)*"

        embed = {
            "title": _clip(f"{title_prefix} — {fix_text(offer.offer_name)}", 250),
            "description": links_block,
            "fields": [
                {
                    "name": "🎯 Nicho & Busca",
                    "value": _clip(f"**{niche_name(offer)}**\nTermo: `{offer.discovered_keyword or '-'}`", 1020),
                    "inline": True,
                },
                {
                    "name": "👤 Anunciante",
                    "value": _clip(f"**{offer.advertiser_name}**\nPage ID: `{offer.page_id or '-'}`", 1020),
                    "inline": True,
                },
                {
                    "name": "💰 Ticket & Checkout",
                    "value": _clip(f"**{offer.price_display or 'A confirmar'}**\nCheckout: `{offer.checkout_platform or 'desconhecido'}`", 1020),
                    "inline": True,
                },
                {
                    "name": "📊 Métricas na Meta",
                    "value": _clip(
                        f"**{offer.active_ads_count} anúncios ativos** (`{offer.video_ads_count}` vídeos / `{offer.image_ads_count}` imagens)\n"
                        f"Tempo ativo: **{offer.days_running} dias** (início `{offer.oldest_ad_start_date or '?'}` | último `{offer.newest_ad_start_date or '?'}`)",
                        1020,
                    ),
                    "inline": False,
                },
                {
                    "name": "🧩 Estrutura da Página",
                    "value": " • ".join(flags),
                    "inline": False,
                },
                {
                    "name": "📈 Classificação Inicial (Método Guilherme)",
                    "value": status_note,
                    "inline": False,
                },
            ],
            "footer": {"text": f"Offer Radar 24/7 • Recanto Seletto • {iso_now()}"},
        }
        tags = niche_tags(offer)
        embed["description"] = _clip(f"🏷️ {tags}\n" + embed["description"], 3900)
        return self._post_offer("encontradas", offer, tags, embed)

    def send_oferta_validada(self, offer: OfferRow, snapshots: list[OfferSnapshotRow]) -> bool:
        niche_url = offer.niche_library_url or ad_library_keyword_url(offer.discovered_keyword or offer.niche)
        lp_line = f"🛒 **[Abrir Site / Página de Vendas]({offer.sales_page_url})**" if offer.sales_page_url else "🛒 *Página de vendas não exposta*"
        links_block = (
            f"📢 **[Ver Oferta na Biblioteca da Meta ({offer.active_ads_count} Ads Ativos)]({offer.ad_library_url})**\n"
            f"{lp_line}\n"
            f"🧭 **[Ver Busca do Nicho na Biblioteca da Meta]({niche_url})**"
        )

        hist_lines = []
        for s in snapshots[-5:]:
            d_str = f"+{s.net_ads_delta}" if s.net_ads_delta > 0 else str(s.net_ads_delta)
            hist_lines.append(
                f"`{s.captured_date}`: **{s.active_ads_count} ads** (`+{s.new_ads_published}` / `-{s.deactivated_ads}`, saldo `{d_str}`) • Score `{s.score_total}`"
            )
        hist_text = "\n".join(hist_lines) if hist_lines else "Snapshot validado na Biblioteca da Meta."

        bd = json.loads(offer.score_breakdown_json or "{}")
        bd_text = (
            f"Ads `{bd.get('A_volume_anuncios', 0)}/25` • Tempo `{bd.get('B_tempo_veiculacao', 0)}/20` • "
            f"Evolução/Mix `{bd.get('C_evolucao_e_criativos', 0)}/20` • LP/Ticket `{bd.get('D_pagina_ticket_checkout', 0)}/15` • "
            f"Concorrência `{bd.get('E_concorrencia_pivotagem', 0)}/10` • Produção `{bd.get('F_facilidade_producao', 0)}/10`"
        )

        copy_preview = ""
        if offer.sample_headline:
            copy_preview += f"**Título:** {offer.sample_headline}\n"
        if offer.sample_copy:
            copy_preview += _clip(offer.sample_copy, 360)

        badge = "🏆 RECOMENDADA PARA TESTE" if offer.category == "Recomendada para teste" else "🔥 COM INDÍCIOS DE ESCALA"

        embed = {
            "title": _clip(f"{badge} ({offer.score_total}/100) — {fix_text(offer.offer_name)}", 250),
            "description": links_block,
            "fields": [
                {
                    "name": "🎯 Nicho & Anunciante",
                    "value": _clip(f"**{niche_name(offer)}**\nPágina: `{offer.advertiser_name}` (`{offer.page_id or '-'}`)", 1020),
                    "inline": True,
                },
                {
                    "name": "💰 Ticket & Checkout",
                    "value": _clip(f"**{offer.price_display or '-'}**\nCheckout: `{offer.checkout_platform or '-'}`", 1020),
                    "inline": True,
                },
                {
                    "name": "📊 Escala & Criativos",
                    "value": _clip(
                        f"**{offer.active_ads_count} ads ativos** (`{offer.video_ads_count}`V / `{offer.image_ads_count}`I)\n"
                        f"**{offer.days_running} dias** rodando • `{offer.monitoring_days_count}/5` dias no Radar",
                        1020,
                    ),
                    "inline": True,
                },
                {
                    "name": "📈 Histórico de Evolução (Monitoramento)",
                    "value": _clip(hist_text, 1020),
                    "inline": False,
                },
                {
                    "name": "📝 Copy / Ângulo Capturado",
                    "value": _clip(copy_preview or "Faceless low ticket direto para página de vendas.", 1020),
                    "inline": False,
                },
                {
                    "name": "🧠 Como Modelar sem Clonar (Subnichos 4º–6º — Método Guilherme)",
                    "value": _clip(offer.differentiation_4_to_6, 1020),
                    "inline": False,
                },
                {
                    "name": "🧮 Matriz de Pontuação Guilherme",
                    "value": bd_text,
                    "inline": False,
                },
            ],
            "footer": {"text": f"Offer Radar 24/7 • #ofertas-validadas • {iso_now()}"},
        }
        tags = niche_tags(offer)
        embed["description"] = _clip(f"🏷️ {tags}\n" + embed["description"], 3900)
        return self._post_offer("validadas", offer, tags, embed)

    def send_cycle_status(self, new_offers: int, monitored: int, best: OfferRow | None, min_score: int) -> bool:
        """Embed curto quando o ciclo não encontrou nada acima do corte: mostra que o radar está vivo."""
        fields = [
            {"name": "🆕 Ofertas novas", "value": str(new_offers), "inline": True},
            {"name": "🔁 Reauditadas", "value": str(monitored), "inline": True},
            {"name": "🎯 Nota mínima", "value": f"{min_score}+", "inline": True},
        ]
        if best is not None:
            link = f"\n[Ver página de vendas]({best.sales_page_url})" if best.sales_page_url else ""
            fields.append({
                "name": "🏅 Melhor do ciclo (abaixo do corte)",
                "value": _clip(f"**{best.advertiser_name}**\n{best.score_total}/100 • {best.category} • {best.active_ads_count} anúncios{link}"),
                "inline": False,
            })
        embed = {
            "title": "🟢 Radar rodou",
            "description": f"Nenhuma oferta nova com nota {min_score}+ neste ciclo.",
            "color": 0x4F545C,
            "fields": fields,
            "timestamp": iso_now(),
        }
        return self._post_payload("encontradas", {"embeds": [embed], "allowed_mentions": {"parse": []}})

    def send_daily_digest(self, top_offers: list[OfferRow], stats: dict[str, Any]) -> bool:
        lines = []
        for idx, o in enumerate(top_offers[:8], 1):
            lp = f"[Site]({o.sales_page_url})" if o.sales_page_url else "s/ link"
            meta = f"[Meta Ads]({o.ad_library_url})"
            lines.append(
                f"{tier_for(o.score_total)[4]} **{idx}. {fix_text(o.offer_name)}** — `{o.score_total}/100` (*{o.category}*)\n"
                f"   └ `{niche_name(o)}` • **{o.active_ads_count} ads** ({o.days_running}d) • {o.price_display or '-'} • {meta} | {lp}"
            )
        body = "\n".join(lines) if lines else "Nenhuma oferta ativa acima da linha de corte hoje."

        embed = {
            "title": f"📊 Consolidado Diário Offer Radar — {stats.get('date')}",
            "description": _clip(body, 3900),
            "color": 0x1ABC9C,
            "fields": [
                {
                    "name": "⚙️ Resumo Operacional 24h",
                    "value": (
                        f"Ciclos: `{stats.get('runs_today', 0)}` • Novas ofertas: `{stats.get('new_today', 0)}` • "
                        f"Monitoradas: `{stats.get('monitored_today', 0)}` • Total no banco: `{stats.get('total_offers', 0)}`"
                    ),
                    "inline": False,
                }
            ],
            "footer": {"text": f"Offer Radar 24/7 • Recanto Seletto • {iso_now()}"},
        }
        return self._post_payload("validadas", {"username": "Offer Radar 24/7", "embeds": [embed]})
