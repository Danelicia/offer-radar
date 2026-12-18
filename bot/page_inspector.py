from __future__ import annotations

import hashlib
import html
import re
from typing import Any

import requests
from playwright.async_api import BrowserContext

from bot.db import normalize_url

CHECKOUT_PATTERNS: dict[str, str] = {
    "cakto": r"cakto\.com\.br",
    "kiwify": r"kiwify\.com\.br",
    "hotmart": r"hotmart\.com",
    "kirvano": r"kirvano\.com",
    "lowify": r"lowify\.com\.br",
    "wiven": r"wiven\.com\.br",
    "payt": r"payt\.com\.br",
    "wiapy": r"wiapy\.com",
    "perfectpay": r"perfectpay\.com\.br",
    "greenn": r"greenn\.com\.br",
    "pepper": r"pepper\.com\.br",
    "lastlink": r"lastlink\.com",
    "eduzz": r"eduzz\.com",
    "monetizze": r"monetizze\.com\.br",
    "braip": r"braip\.com",
    "hubla": r"hub\.la",
    "ggcheckout": r"ggcheckout\.com",
    "vega": r"vegacheckout\.com\.br",
    "zouti": r"zouti\.com\.br",
}

CAPTCHA_MARKERS = (
    "cf-turnstile",
    "Verify you are human",
    "Just a moment...",
    "g-recaptcha",
    "hcaptcha",
    "Attention Required! | Cloudflare",
)


def _parse_html_payload(final_url: str, body: str) -> dict[str, Any]:
    norm = normalize_url(final_url)
    low_url = norm.lower()

    title = ""
    m_title = re.search(r"<title[^>]*>(.*?)</title>", body, flags=re.I | re.S)
    if m_title:
        title = html.unescape(re.sub(r"\s+", " ", m_title.group(1))).strip()

    h1s = []
    for h in re.findall(r"<h[12][^>]*>(.*?)</h[12]>", body, flags=re.I | re.S)[:10]:
        t = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", h))).strip()
        if t and t not in h1s:
            h1s.append(t)

    hrefs = re.findall(r'href=["\']([^"\']+)["\']', body, flags=re.I)
    wa_links = [u for u in hrefs if any(w in u.lower() for w in ("wa.me/", "api.whatsapp.com"))]

    checkout_platform = "desconhecido"
    checkout_links: list[str] = []
    for name, pat in CHECKOUT_PATTERNS.items():
        m_links = [u for u in hrefs if re.search(pat, u, flags=re.I)]
        if m_links or re.search(pat, body, flags=re.I):
            checkout_platform = name
            checkout_links.extend(m_links[:4])
            break

    vis_raw = re.sub(r"<(script|style|noscript)[^>]*>.*?</\1>", " ", body, flags=re.I | re.S)
    vis_txt = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", vis_raw))).strip()
    low_txt = vis_txt.lower()
    word_count = len(vis_txt.split())

    funnel_type = "landing_page"
    host = re.sub(r"^https?://", "", low_url).split("/")[0]
    if host.endswith(("facebook.com", "instagram.com", "fb.com", "fb.me", "linktr.ee")):
        funnel_type = "no_landing"
    elif any(w in low_url for w in ("wa.me/", "api.whatsapp.com", "whatsapp.com")):
        funnel_type = "whatsapp"
    elif any(q in low_url for q in ("/quiz", "/diagnostico", "inlead.digital", "xquiz")):
        funnel_type = "quiz"
    elif any(e in low_url for e in ("/collections/", "/products/", "/loja/", "/carrinho")):
        funnel_type = "ecommerce"
    elif wa_links and not checkout_links and checkout_platform == "desconhecido" and word_count < 350:
        funnel_type = "whatsapp"

    raw_prices = re.findall(r"R\$\s*(\d{1,3}(?:[.,]\d{2})?)", vis_txt, flags=re.I)
    parsed_prices: set[float] = set()
    for p in raw_prices:
        has_cents = ("," in p) or ("." in p)
        val = round(float(p.replace(".", "").replace(",", ".")) if "," in p else float(p), 2)
        # Ignorar números soltos < R$ 7 que não tenham centavos (.90/.99), ex.: "R$ 4 em linha"
        if val < 7.0 and not has_cents:
            continue
        if 3.5 <= val <= 297.0:
            parsed_prices.add(val)
    if not parsed_prices:
        # Fallback: páginas SPA/Lovable guardam preço em scripts; só aceita formato com centavos (R$ 9,90).
        for p in re.findall(r"R\$\s*(\d{1,2},\d{2})", body):
            v = round(float(p.replace(",", ".")), 2)
            if 7.0 <= v <= 97.0:
                parsed_prices.add(v)
    vals = sorted(parsed_prices)
    low_vals = [v for v in vals if 3.5 <= v <= 97.0]
    p_front = low_vals[0] if low_vals else None
    p_prem = None
    has_two_plans = False
    if p_front is not None:
        higher = [v for v in low_vals if v >= p_front + 6.0 and v <= 59.9]
        if higher:
            p_prem = higher[0]
            has_two_plans = True

    has_upgrade_popup = any(
        k in low_txt for k in ("espere! você pode levar", "espera! leva o kit", "oferta especial antes de continuar")
    )
    has_vsl = bool(
        re.search(
            r"(<video\b|converteai\.net|vturb|pandavideo|scripts\.converteai|player\.vimeo|youtube\.com/embed)",
            body,
            flags=re.I,
        )
    )
    has_mockup = bool(re.search(r"\.(webp|png|jpg|jpeg)", body, flags=re.I))
    has_testimonials = any(
        k in low_txt
        for k in ("depoimento", "quem comprou", "o que dizem", "clientes satisfeitos", "quem usa, fala", "avaliações")
    )
    has_bonuses = any(
        k in low_txt for k in ("bônus 1", "bônus #1", "bônus exclusivo", "bônus grátis", "bônus de presente", "tem bônus")
    )

    stable_txt = re.sub(r"\b\d{1,2}:\d{2}(:\d{2})?\b", "", low_txt)
    page_hash = hashlib.sha256(stable_txt.encode("utf-8")).hexdigest()[:16] if stable_txt else ""

    return {
        "normalized_url": norm,
        "reachable": True,
        "gated": False,
        "title": title,
        "h1_list": h1s,
        "prices_found": vals,
        "price_front": p_front,
        "price_premium": p_prem,
        "has_two_plans": has_two_plans,
        "has_upgrade_popup": has_upgrade_popup,
        "checkout_platform": checkout_platform,
        "funnel_type": funnel_type,
        "has_vsl": has_vsl,
        "has_mockup": has_mockup,
        "has_testimonials": has_testimonials,
        "has_visual_bonuses": has_bonuses,
        "word_count": word_count,
        "page_hash": page_hash,
    }


async def inspect_landing_page(url: str, browser_ctx: BrowserContext | None = None) -> dict[str, Any]:
    """
    Inspeciona página de vendas via HTTP rápido e, se for SPA React/Lovable (word_count < 40),
    renderiza brevemente no Playwright (respeitando bloqueios e sem tocar em CAPTCHAs).
    """
    norm = normalize_url(url)
    empty = {
        "normalized_url": norm,
        "reachable": False,
        "gated": False,
        "title": "",
        "h1_list": [],
        "prices_found": [],
        "price_front": None,
        "price_premium": None,
        "has_two_plans": False,
        "has_upgrade_popup": False,
        "checkout_platform": "desconhecido",
        "funnel_type": "landing_page",
        "has_vsl": False,
        "has_mockup": False,
        "has_testimonials": False,
        "has_visual_bonuses": False,
        "word_count": 0,
        "page_hash": "",
    }
    if not norm:
        return empty
    if any(w in norm.lower() for w in ("wa.me/", "api.whatsapp.com", "whatsapp.com")):
        empty["funnel_type"] = "whatsapp"
        return empty

    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
        "Accept-Language": "pt-BR,pt;q=0.9",
    }
    parsed: dict[str, Any] | None = None
    try:
        resp = requests.get(norm, headers=headers, timeout=14, allow_redirects=True)
        body = resp.text or ""
        if resp.status_code in (401, 403, 429, 503) or any(m in body for m in CAPTCHA_MARKERS):
            empty["gated"] = True
            return empty
        if resp.status_code == 200:
            parsed = _parse_html_payload(resp.url, body)
    except Exception:
        parsed = None

    # Se for SPA client-rendered (ex.: Lovable / Vite com < 40 palavras no HTML estático) e tivermos Playwright aberto:
    if browser_ctx is not None and (parsed is None or parsed.get("word_count", 0) < 40):
        page = await browser_ctx.new_page()
        try:
            await page.goto(norm, wait_until="domcontentloaded", timeout=18000)
            await page.wait_for_timeout(2500)
            rendered_html = await page.content()
            if any(m in rendered_html for m in CAPTCHA_MARKERS):
                empty["gated"] = True
                return empty
            parsed = _parse_html_payload(page.url, rendered_html)
        except Exception:
            pass
        finally:
            await page.close()

    return parsed or empty
