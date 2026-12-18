from __future__ import annotations

import asyncio
import json
import logging
import re
from datetime import datetime
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

from playwright.async_api import Browser, BrowserContext, Page, Response, async_playwright

from bot.config import TZ_BR, ad_library_keyword_url, ad_library_page_url, now_br

logger = logging.getLogger("offer_radar.meta")

INVALID_DEST_DOMAINS = (
    "facebook.com",
    "instagram.com",
    "wa.me",
    "whatsapp.com",
    "api.whatsapp.com",
    "m.me",
    "messenger.com",
    "t.me",
)

PERSONAL_EXPERT_CATEGORIES = (
    "public figure",
    "figura pública",
    "personal blog",
    "blog pessoal",
    "journalist",
    "athlete",
    "politician",
    "doctor",
    "lawyer",
)

# Nomes de páginas que indicam especialista real vendendo a própria autoridade (Vídeos 3, 5 e 6).
EXPERT_ROLE_WORDS = (
    "coach", "mentor", "mentora", "dr.", "dra.", "doutor", "doutora", "psicólog", "psicolog",
    "nutricionista", "personal trainer", "pastor", "pastora", "terapeuta", "advogad", "médic", "medic",
    "fisioterapeuta", "esteticista", "consultor", "consultora", "oficial",
)
EXPERT_MIN_LIKES = 15_000


def is_probable_expert(page_name: str, page_likes: int, page_cats: list[str] | set[str]) -> bool:
    """Heurística de 'expert/rosto real' (Guilherme: 57k seguidores = expert; persona genérica = ok)."""
    cats = [str(c).lower() for c in page_cats]
    personal_cat = any(any(pc in cat for pc in PERSONAL_EXPERT_CATEGORIES) for cat in cats)
    if personal_cat and page_likes >= EXPERT_MIN_LIKES:
        return True
    name = (page_name or "").lower()
    if any(w in name for w in EXPERT_ROLE_WORDS) and (personal_cat or page_likes >= 3_000):
        return True
    return False


def _unwrap_fb_link(raw_url: str | None) -> str:
    if not raw_url:
        return ""
    u = raw_url.strip()
    if "l.facebook.com/l.php" in u:
        q = parse_qs(urlparse(u).query)
        if "u" in q and q["u"]:
            return unquote(q["u"][0])
    return u


def _extract_ad_nodes(obj: Any, out: list[dict[str, Any]]) -> None:
    if isinstance(obj, dict):
        if ("ad_archive_id" in obj or "adArchiveID" in obj) and (
            "snapshot" in obj or "page_id" in obj or "pageID" in obj
        ):
            out.append(obj)
        else:
            for v in obj.values():
                _extract_ad_nodes(v, out)
    elif isinstance(obj, list):
        for item in obj:
            _extract_ad_nodes(item, out)


def _first_image_url(snap: dict[str, Any], cards: list[Any]) -> str:
    for im in (snap.get("images") or []):
        if isinstance(im, dict):
            u = im.get("original_image_url") or im.get("resized_image_url")
            if u:
                return str(u)
    for v in (snap.get("videos") or []):
        if isinstance(v, dict) and v.get("video_preview_image_url"):
            return str(v["video_preview_image_url"])
    for c in cards:
        if isinstance(c, dict):
            u = c.get("original_image_url") or c.get("resized_image_url") or c.get("video_preview_image_url")
            if u:
                return str(u)
    return ""


def _normalize_node(node: dict[str, Any]) -> dict[str, Any] | None:
    snap = node.get("snapshot") or {}
    if not isinstance(snap, dict):
        snap = {}
    ad_id = str(node.get("ad_archive_id") or node.get("adArchiveID") or "").strip()
    page_id = str(node.get("page_id") or node.get("pageID") or snap.get("page_id") or "").strip()
    page_name = str(node.get("page_name") or snap.get("page_name") or "").strip()
    if not ad_id or not page_id:
        return None

    cards = snap.get("cards") or []
    link_url = _unwrap_fb_link(snap.get("link_url"))
    if not link_url and cards and isinstance(cards[0], dict):
        link_url = _unwrap_fb_link(cards[0].get("link_url"))

    body_obj = snap.get("body")
    body_txt = ""
    if isinstance(body_obj, dict):
        body_txt = str(body_obj.get("text") or "")
    elif isinstance(body_obj, str):
        body_txt = body_obj
    if not body_txt and cards and isinstance(cards[0], dict):
        cb = cards[0].get("body")
        body_txt = cb.get("text", "") if isinstance(cb, dict) else str(cb or "")

    title = str(snap.get("title") or "")
    if not title and cards and isinstance(cards[0], dict):
        title = str(cards[0].get("title") or "")

    videos = snap.get("videos") or []
    images = snap.get("images") or []
    card_videos = sum(1 for c in cards if isinstance(c, dict) and (c.get("video_hd_url") or c.get("video_sd_url")))
    card_images = sum(1 for c in cards if isinstance(c, dict) and c.get("original_image_url") and not c.get("video_sd_url"))

    is_video = (len(videos) + card_videos) > 0 or str(snap.get("display_format") or "").upper() == "VIDEO"
    is_image = not is_video and ((len(images) + card_images) > 0 or True)

    start_ts = node.get("start_date") or node.get("startDate")
    start_date_str = None
    if isinstance(start_ts, (int, float)) and start_ts > 1_000_000_000:
        # Nota: Meta start_date pode vir em epoch segundos reais
        try:
            dt = datetime.fromtimestamp(int(start_ts), tz=TZ_BR).date()
            # Proteção caso timestamp venha com offset futuro da Meta: limitar a hoje
            if dt > now_br().date():
                dt = now_br().date()
            start_date_str = dt.isoformat()
        except Exception:
            start_date_str = None

    collation_count = int(node.get("collation_count") or 1)
    cta_type = str(snap.get("cta_type") or "").upper()
    page_likes = int(snap.get("page_like_count") or 0)
    page_cats = [str(c).lower() for c in (snap.get("page_categories") or [])]

    return {
        "ad_archive_id": ad_id,
        "page_id": page_id,
        "page_name": page_name or f"Page {page_id}",
        "collation_count": max(1, collation_count),
        "start_date": start_date_str,
        "cta_type": cta_type,
        "cta_text": str(snap.get("cta_text") or ""),
        "link_url": link_url,
        "title": title.strip(),
        "body": body_txt.strip(),
        "is_video": is_video,
        "is_image": is_image,
        "page_like_count": page_likes,
        "page_categories": page_cats,
        "profile_pic_url": str(snap.get("page_profile_picture_url") or ""),
        "creative_img_url": _first_image_url(snap, cards),
    }


def _is_disqualified_at_card_level(ad: dict[str, Any]) -> tuple[bool, str]:
    cta = ad["cta_type"]
    link = (ad["link_url"] or "").lower()
    title = (ad["title"] or "").lower()

    if cta in ("WHATSAPP_MESSAGE", "SEND_MESSAGE", "CALL_NOW", "MESSAGE_PAGE"):
        return True, "whatsapp_cta"
    if not link or any(d in link for d in INVALID_DEST_DOMAINS):
        return True, "no_external_landing_page"
    if "{{product." in title or "/collections/" in link or "/products/" in link:
        return True, "ecommerce_catalog"
    # Filtro Expert / Grande Influenciador (Vídeo 6: 57k seguidores)
    if is_probable_expert(ad.get("page_name", ""), ad["page_like_count"], ad["page_categories"]):
        return True, "real_expert_high_authority"
    return False, ""


class MetaAdLibraryCollector:
    """
    Coletor headless enxuto em Playwright.
    Abre sessões limpas com bloqueio de download de vídeo pesado (.mp4) para gastar pouquíssima RAM/banda
    em hosts gratuitos (512MB+), respeitando rate limits e sem jamais contornar bloqueios ou CAPTCHAs.
    """

    def __init__(self, headless: bool = True) -> None:
        self.headless = headless
        self._pw = None
        self.browser: Browser | None = None
        self.context: BrowserContext | None = None

    async def __aenter__(self) -> "MetaAdLibraryCollector":
        self._pw = await async_playwright().start()
        self.browser = await self._pw.chromium.launch(headless=self.headless)
        self.context = await self.browser.new_context(
            locale="pt-BR",
            timezone_id="America/Sao_Paulo",
            viewport={"width": 1366, "height": 900},
        )
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        if self.context:
            await self.context.close()
        if self.browser:
            await self.browser.close()
        if self._pw:
            await self._pw.stop()

    async def _collect_page_nodes(self, url: str, scrolls: int = 2) -> tuple[list[dict[str, Any]], int | None, bool]:
        assert self.context is not None
        raw_nodes: list[dict[str, Any]] = []
        page: Page = await self.context.new_page()

        async def handle_resp(resp: Response) -> None:
            if "/api/graphql" in resp.url and resp.status == 200:
                try:
                    txt = await resp.text()
                    for line in txt.splitlines():
                        s = line.strip()
                        if not s:
                            continue
                        if s.startswith("for (;;);"):
                            s = s[9:]
                        try:
                            _extract_ad_nodes(json.loads(s), raw_nodes)
                        except Exception:
                            pass
                except Exception:
                    pass

        page.on("response", handle_resp)
        header_total: int | None = None
        gated = False

        try:
            await asyncio.sleep(1.5)
            resp = await page.goto(url, wait_until="domcontentloaded", timeout=40000)
            if resp and resp.status == 429:
                logger.warning("Meta Ad Library retornou HTTP 429 — respeitando rate limit.")
                return [], None, True

            # Aguarda o bootstrap normal de sessão da página pública da Meta Ad Library
            await page.wait_for_timeout(5000)
            cur_url = page.url.lower()
            if "/login" in cur_url or "/checkpoint" in cur_url:
                logger.warning("Redirecionado para login/checkpoint — interrompendo coleta sem contornar.")
                return [], None, True

            html_content = await page.content()
            for m in re.finditer(r'<script[^>]*type="application/json"[^>]*>(.*?)</script>', html_content, flags=re.S):
                try:
                    _extract_ad_nodes(json.loads(m.group(1)), raw_nodes)
                except Exception:
                    pass

            body_text = await page.inner_text("body")
            m_res = re.search(r"~?\s*([\d\.]+)\s+resultados?", body_text, flags=re.I)
            if m_res:
                digits = re.sub(r"\D", "", m_res.group(1))
                if digits:
                    header_total = int(digits)

            for _ in range(scrolls):
                await page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
                await page.wait_for_timeout(2400)

        except Exception as exc:
            logger.warning("Erro ao carregar %s: %s", url, exc)
        finally:
            await page.close()

        # Deduplicar por ad_archive_id
        by_id: dict[str, dict[str, Any]] = {}
        for rn in raw_nodes:
            norm = _normalize_node(rn)
            if norm and norm["ad_archive_id"] not in by_id:
                by_id[norm["ad_archive_id"]] = norm

        return list(by_id.values()), header_total, gated

    async def search_keyword_candidates(self, keyword: str, max_candidates: int = 4) -> list[dict[str, Any]]:
        """
        Etapa 1 do Método Guilherme: pesquisa palavra-chave na Biblioteca da Meta
        e seleciona anunciantes com >= 2 anúncios no card (collation_count >= 2)
        ou 2+ cards repetidos apontando para Landing Page externa.
        """
        url = ad_library_keyword_url(keyword)
        ads, _total, gated = await self._collect_page_nodes(url, scrolls=2)
        if gated or not ads:
            return []

        grouped: dict[str, list[dict[str, Any]]] = {}
        for ad in ads:
            disq, _reason = _is_disqualified_at_card_level(ad)
            if disq:
                continue
            grouped.setdefault(ad["page_id"], []).append(ad)

        candidates: list[dict[str, Any]] = []
        for pid, p_ads in grouped.items():
            total_visible_ads = sum(a["collation_count"] for a in p_ads)
            # Regra Guilherme Etapa 1: acima de 2 resultados/variações na busca (ou >= 2 cards)
            if total_visible_ads < 2 and len(p_ads) < 2:
                continue
            best = max(p_ads, key=lambda x: x["collation_count"])
            candidates.append(
                {
                    "page_id": pid,
                    "advertiser_name": best["page_name"],
                    "keyword_card_ads_count": total_visible_ads,
                    "sample_sales_url": best["link_url"],
                    "discovered_keyword": keyword,
                }
            )

        candidates.sort(key=lambda c: c["keyword_card_ads_count"], reverse=True)
        return candidates[:max_candidates]

    async def audit_advertiser_page(self, page_id: str, advertiser_name: str = "") -> dict[str, Any] | None:
        """
        Etapa 2 do Método Guilherme: abre a página completa do anunciante (view_all_page_id)
        para medir o volume real de anúncios ativos, datas mais antiga/recente e mix vídeo/imagem.
        """
        url = ad_library_page_url(page_id, advertiser_name)
        ads, header_total, gated = await self._collect_page_nodes(url, scrolls=2)
        if gated:
            return None
        if not ads and header_total is None:
            return None

        summed_collation = sum(a["collation_count"] for a in ads)
        active_ads_count = header_total if (header_total is not None and header_total > 0) else summed_collation

        dates = sorted(a["start_date"] for a in ads if a.get("start_date"))
        oldest_date = dates[0] if dates else today_iso()
        newest_date = dates[-1] if dates else oldest_date
        try:
            days_running = max(0, (now_br().date() - datetime.strptime(oldest_date, "%Y-%m-%d").date()).days)
        except Exception:
            days_running = 0

        v_count = sum(a["collation_count"] for a in ads if a["is_video"])
        i_count = sum(a["collation_count"] for a in ads if not a["is_video"])
        # Ajustar proporcionalmente caso header_total seja maior que os cards rolados
        # (também quando a soma de collation_count ultrapassa o total: vídeos+imagens deve fechar com os anúncios ativos)
        if active_ads_count > 0 and (v_count + i_count) > 0 and active_ads_count != (v_count + i_count):
            ratio_v = v_count / (v_count + i_count)
            v_count = round(active_ads_count * ratio_v)
            i_count = max(0, active_ads_count - v_count)

        # Escolher link externo principal (ignorando links internos facebook/whatsapp)
        url_freq: dict[str, int] = {}
        for a in ads:
            lu = a["link_url"]
            if lu and not any(d in lu.lower() for d in INVALID_DEST_DOMAINS):
                url_freq[lu] = url_freq.get(lu, 0) + a["collation_count"]
        primary_lp = max(url_freq, key=url_freq.get) if url_freq else (ads[0]["link_url"] if ads else "")

        best_ad = max(ads, key=lambda x: x["collation_count"]) if ads else {}
        page_likes = max((a["page_like_count"] for a in ads), default=0)
        all_cats = {c for a in ads for c in a["page_categories"]}
        has_expert = is_probable_expert(
            best_ad.get("page_name") or advertiser_name, page_likes, all_cats
        )

        return {
            "page_id": page_id,
            "advertiser_name": best_ad.get("page_name") or advertiser_name,
            "ad_library_url": url,
            "active_ads_count": active_ads_count,
            "oldest_ad_start_date": oldest_date,
            "newest_ad_start_date": newest_date,
            "days_running": days_running,
            "video_ads_count": v_count,
            "image_ads_count": i_count,
            "sales_page_url": primary_lp,
            "sample_headline": best_ad.get("title") or "",
            "sample_copy": (best_ad.get("body") or "")[:500],
            "profile_pic_url": next((a.get("profile_pic_url") for a in ads if a.get("profile_pic_url")), ""),
            "creative_img_url": best_ad.get("creative_img_url") or next((a.get("creative_img_url") for a in ads if a.get("creative_img_url")), ""),
            "page_like_count": page_likes,
            "has_real_expert_face": has_expert,
            "ad_archive_ids": [a["ad_archive_id"] for a in ads],
        }


def today_iso() -> str:
    return now_br().date().isoformat()
