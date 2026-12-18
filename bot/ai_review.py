"""Segunda opinião com Gemini (API gratuita) só para ofertas que já parecem boas.

- Usa a chave do ambiente GEMINI_API_KEY (nunca gravada no código).
- Sem chave, ou em qualquer erro, devolve None e o radar segue só com as regras.
- Limite de chamadas por execução para respeitar a cota grátis.
"""
from __future__ import annotations

import json
import logging
import os
from typing import Any

import requests

logger = logging.getLogger("offer_radar.ai")

MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip() or "gemini-2.5-flash"
MIN_SCORE_FOR_AI = int(os.getenv("AI_MIN_SCORE", "70"))
MAX_CALLS_PER_RUN = int(os.getenv("AI_MAX_CALLS_PER_RUN", "8"))
_calls_this_run = 0
_model_cache: str | None = None


def _discover_model(key: str) -> str | None:
    """Pergunta à própria API quais modelos a chave pode usar e escolhe um 'flash' recente com generateContent."""
    try:
        r = requests.get(
            "https://generativelanguage.googleapis.com/v1beta/models?pageSize=200",
            headers={"x-goog-api-key": key},
            timeout=20,
        )
        if r.status_code != 200:
            logger.warning("Gemini: lista de modelos HTTP %s", r.status_code)
            return None
        names = [
            m["name"].split("/", 1)[-1]
            for m in r.json().get("models", [])
            if "generateContent" in (m.get("supportedGenerationMethods") or [])
        ]
        logger.info("Gemini: modelos disponíveis (amostra): %s", ", ".join(names[:12]))
        flash = [n for n in names if "flash" in n and not any(x in n for x in ("image", "tts", "live", "audio", "thinking", "exp", "preview-"))]
        flash_lite = [n for n in flash if "lite" in n]
        pool = [n for n in flash if n not in flash_lite] or flash_lite or names
        return sorted(pool, reverse=True)[0] if pool else None
    except Exception as exc:
        logger.warning("Gemini: não consegui listar modelos: %s", str(exc)[:100])
        return None

PROMPT = """Você revisa ofertas de infoproduto low ticket (Brasil) pela metodologia do Guilherme Ferreira.
Regras dele: descartar quando quem vende é um expert real que usa o próprio rosto/autoridade (ex.: perfil com muitos seguidores,
"meu nome é", "sou formado/especialista"); persona genérica sem autoridade é válida; descartar funil de WhatsApp, quiz ou loja.
Responda SOMENTE um JSON com as chaves:
  "expert_real": true|false|null  (null se não der para saber),
  "confianca": "alta"|"media"|"baixa",
  "nicho": "rótulo curto do nicho real do produto",
  "motivo": "uma frase curta em português".
Se vierem imagens: a 1ª é a foto de perfil da página e a 2ª, um criativo do anúncio. Diga se aparece o ROSTO de uma pessoa real
(foto de gente, não logo/ilustração/mascote) posicionada como autoridade/vendedor. Inclua a chave "rosto_visivel": true|false|null e
"tipo_imagem": "pessoa real"|"logo"|"ilustracao"|"produto"|"outro", e "infoproduto_digital": true|false|null
(true só se o que se vende é produto digital tipo PDF/curso/app; false para serviço local, loja, produto físico, consultoria).
Dados da oferta:
"""


def is_enabled() -> bool:
    return bool(os.getenv("GEMINI_API_KEY", "").strip())


CANDIDATES = ["gemini-flash-lite-latest", "gemini-flash-latest"]
_bad_models: set[str] = set()


def _call(key: str, model: str, body: dict) -> requests.Response:
    return requests.post(
        f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
        headers={"x-goog-api-key": key, "Content-Type": "application/json"},
        json=body,
        timeout=30,
    )


def _fetch_image(url: str) -> dict[str, Any] | None:
    """Baixa uma imagem pública pequena e devolve no formato inline_data do Gemini (ou None)."""
    if not url or not url.startswith("https://"):
        return None
    try:
        r = requests.get(url, timeout=15, headers={"User-Agent": "Mozilla/5.0"})
        ctype = (r.headers.get("content-type") or "").split(";")[0].strip().lower()
        if r.status_code != 200 or not ctype.startswith("image/") or len(r.content) > 2_500_000:
            return None
        import base64
        return {"inline_data": {"mime_type": ctype, "data": base64.b64encode(r.content).decode()}}
    except Exception:
        return None


def review_offer(info: dict[str, Any]) -> dict[str, Any] | None:
    """info: dados da oferta. Tenta modelos estáveis em ordem; 404/429 descarta o modelo e tenta o próximo."""
    global _calls_this_run
    key = os.getenv("GEMINI_API_KEY", "").strip()
    if not key or _calls_this_run >= MAX_CALLS_PER_RUN:
        return None
    _calls_this_run += 1
    parts: list[dict[str, Any]] = [{"text": PROMPT + json.dumps({k: v for k, v in info.items() if not k.endswith("_url")}, ensure_ascii=False)[:6000]}]
    for k in ("profile_pic_url", "creative_img_url"):
        img = _fetch_image(str(info.get(k) or ""))
        if img:
            parts.append(img)
    logger.info("Gemini: %d imagem(ns) enviada(s)", len(parts) - 1)
    body = {
        "contents": [{"parts": parts}],
        "generationConfig": {"responseMimeType": "application/json", "temperature": 0.1, "maxOutputTokens": 2048},
    }
    try:
        for model in CANDIDATES:
            if model in _bad_models:
                continue
            try:
                r = _call(key, model, body)
            except requests.Timeout:
                logger.warning("Gemini %s demorou demais; tentando outro modelo", model)
                continue
            if r.status_code == 503:  # sobrecarga momentânea: uma nova tentativa curta
                import time as _t
                _t.sleep(4)
                r = _call(key, model, body)
            if r.status_code in (404, 429, 400, 503):
                logger.warning("Gemini %s -> HTTP %s; tentando outro modelo", model, r.status_code)
                _bad_models.add(model)
                continue
            if r.status_code != 200:
                logger.warning("Gemini HTTP %s (seguindo só com as regras)", r.status_code)
                return None
            text = r.json()["candidates"][0]["content"]["parts"][0]["text"]
            data = json.loads(text)
            logger.info("Gemini respondeu com %s", model)
            return data if isinstance(data, dict) else None
        logger.warning("Gemini: nenhum modelo disponível (seguindo só com as regras)")
        return None
    except Exception as exc:  # qualquer falha: não derruba o ciclo
        logger.warning("Gemini indisponível: %s", str(exc)[:120])
        return None
