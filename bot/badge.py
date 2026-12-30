"""Cor por nota, nome do nicho e o selo (imagem) que abre cada oferta no Discord."""
from __future__ import annotations

import io
import math
import re
from typing import Any

from bot.config import BASE_DIR

FONT_PATH = BASE_DIR / "assets" / "fonts" / "DejaVuSans-Bold.ttf"

# (nota mínima, nome, cor, estrelas, bolinha usada no título)
TIERS = [
    (98, "PERFEITA", 0xD4AF37, 5, "🥇"),
    (95, "ELITE", 0xE0245E, 4, "🔴"),
    (90, "MUITO BOA", 0x2ECC71, 3, "🟢"),
    (85, "FORTE", 0x8E44AD, 2, "🟣"),
    (0, "EM OBSERVAÇÃO", 0x607D8B, 1, "⚪"),
]

# Para ofertas que a IA não analisou e cujo grupo de busca não diz o assunto.
NICHE_WORDS: list[tuple[str, tuple[str, ...]]] = [
    ("Segurança do Trabalho", ("sst", "segurança do trabalho", "nr-", "brigada", "cipa")),
    ("Religião e Estudos Bíblicos", ("pregação", "batismo", "púlpito", "devocional", "bíbli", "catequese")),
    ("Contabilidade e Impostos", ("irpf", "imposto de renda", "contáb")),
    ("Música", ("baixista", "harmônico", "violão", "cifra", "partitura", "hits do momento")),
    ("Educação e Professores", ("slides", "professor", "atividades", "pedag", "química")),
    ("Sublimação e Personalizados", ("sublima",)),
    ("Tecnologia", ("tecnologia", "informática")),
    ("Renda Extra", ("renda extra", "que vendem", "revenda", "primeira venda")),
]
_GENERIC = ("formato", "core guilherme", "expandido", "low ticket")


def tier_for(score: int) -> tuple[int, str, int, int, str]:
    return next(t for t in TIERS if score >= t[0])


def fix_text(text: str | None) -> str:
    """Conserta acentos quebrados ("HarmÃ´nico" -> "Harmônico") vindos de páginas lidas com codificação errada."""
    s = text or ""
    if "Ã" in s or "â€" in s:
        for enc in ("cp1252", "latin-1"):
            try:
                return s.encode(enc).decode("utf-8")
            except (UnicodeEncodeError, UnicodeDecodeError):
                continue
    return s


def niche_name(offer: Any) -> str:
    """Assunto real da oferta: o que a IA identificou; senão o nicho do sistema; senão palavras do título."""
    found = [n.strip() for n in re.findall(r"nicho: ([^;|]+);", offer.risks_note or "") if len(n.strip()) >= 4]
    if found:
        return fix_text(found[-1])
    blob = fix_text(f"{offer.offer_name} {offer.sample_headline or ''} {offer.discovered_keyword or ''}").lower()
    system = offer.niche or ""
    if system and not any(g in system.lower() for g in _GENERIC):
        return fix_text(system)
    for label, words in NICHE_WORDS:
        if any(w in blob for w in words):
            return label
    return "Nicho não identificado"


def _star(draw: Any, cx: float, cy: float, r: float, color: str) -> None:
    pts = []
    for i in range(10):
        a = math.pi / 5 * i - math.pi / 2
        rr = r if i % 2 == 0 else r * 0.45
        pts.append((cx + rr * math.cos(a), cy + rr * math.sin(a)))
    draw.polygon(pts, fill=color)


def render_badge(score: int, niche: str) -> bytes:
    """PNG 900x300: nota gigante à esquerda, faixa da nota, estrelas e o nicho em letras grandes."""
    from PIL import Image, ImageDraw, ImageFont

    _, label, color, stars, _ = tier_for(score)
    rgb = ((color >> 16) & 255, (color >> 8) & 255, color & 255)
    ink = "#111111" if score >= 98 or 90 <= score < 95 else "#FFFFFF"
    font = lambda size: ImageFont.truetype(str(FONT_PATH), size)

    img = Image.new("RGB", (900, 300), "#16171A")
    d = ImageDraw.Draw(img)
    d.rectangle((0, 0, 300, 300), fill=rgb)
    d.text((150, 138), str(score), font=font(150), fill=ink, anchor="mm")
    d.text((150, 248), "de 100", font=font(30), fill=ink, anchor="mm")

    d.text((340, 52), label, font=font(40), fill=rgb, anchor="lm")
    for i in range(5):
        _star(d, 356 + i * 46, 104, 19, f"#{color:06X}" if i < stars else "#3A3C42")

    d.text((340, 154), "NICHO", font=font(22), fill="#8B8E96", anchor="lm")
    # quebra o nicho em até 2 linhas, diminuindo a letra até caber
    for size in (50, 44, 38, 32, 28):
        f = font(size)
        lines = [""]
        for word in niche.split():
            test = f"{lines[-1]} {word}".strip()
            if d.textlength(test, font=f) <= 535 or not lines[-1]:
                lines[-1] = test
            else:
                lines.append(word)
        if len(lines) <= 2 and all(d.textlength(t, font=f) <= 535 for t in lines):
            break
    for i, text in enumerate(lines[:2]):
        d.text((340, 180 + i * (size + 8)), text, font=font(size), fill="#FFFFFF", anchor="la")

    out = io.BytesIO()
    img.save(out, format="PNG", optimize=True)
    return out.getvalue()
