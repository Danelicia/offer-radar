#!/usr/bin/env python3
"""
OPERAÇÃO OFFER RADAR 24/7 — Motor Central Persistente
Metodologia base: Guilherme Ferreira (Infoprodutos Low Ticket Brasil)

Funcionalidades:
- Banco de dados SQLite persistente (WAL) com prevenção rigorosa de duplicidades
- Fila rotativa de +55 palavras-chave em 6 famílias de nichos (fórmulas do Guilherme + expansão)
- Monitoramento individual de 3 a 5 dias consecutivos com snapshots históricos completos
- Inspeção segura de páginas de vendas (preços, checkout, VSL/mockup, bônus, depoimentos, diff)
- Pontuação automática de 0 a 100 fiel aos 6 pilares do método Guilherme Ferreira
- Classificação automática nas 7 categorias oficiais
- Geração de Alertas Imediatos (14 campos obrigatórios) sem duplicação sem fatos novos
- Geração de Relatório Diário Consolidado
- Recuperação automática de falhas, checkpoint de retomada e logs de execução
"""
from __future__ import annotations

import argparse
import hashlib
import html
import json
import re
import sqlite3
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, quote_plus, urlparse, urlunparse
from zoneinfo import ZoneInfo

import requests

TZ_BR = ZoneInfo("America/Sao_Paulo")
BASE_DIR = Path(r"C:\Users\Dan\.gemini\antigravity\scratch\offer-radar")
DATA_DIR = BASE_DIR / "data"
REPORTS_DIR = BASE_DIR / "reports"
ALERTS_DIR = REPORTS_DIR / "alerts"
DAILY_DIR = REPORTS_DIR / "daily"
LOGS_DIR = BASE_DIR / "logs"
DB_PATH = DATA_DIR / "offer_radar.db"
CHECKPOINT_PATH = DATA_DIR / "cycle_checkpoint.json"

VALID_CATEGORIES = (
    "Descoberta recente",
    "Em monitoramento",
    "Promissora",
    "Com indícios de escala",
    "Recomendada para teste",
    "Saturada",
    "Descartada",
)

# Fila inicial de palavras-chave: nucleares dos vídeos do Guilherme + expansão sistemática multi-nicho
SEED_KEYWORDS: list[tuple[str, str, int]] = [
    # Prioridade 1: Palavras-chave literais ensinadas nos vídeos do Guilherme + complementadas pelo usuário
    ("dinâmicas apenas 10", "Dinâmicas & Atividades (Core Guilherme)", 1),
    ("renda extra apenas 10", "Renda Extra (Core Guilherme)", 1),
    ("PDF apenas 10", "Formato + Preço (Core Guilherme)", 1),
    ("curso apenas 27", "Curso Low Ticket (Core Guilherme)", 1),
    ("curso apenas 37", "Curso Low Ticket (Core Guilherme)", 1),
    ("renda extra apenas 15", "Renda Extra (Core Guilherme)", 1),
    ("renda extra apenas 17", "Renda Extra (Core Guilherme)", 1),
    ("renda extra apenas 19", "Renda Extra (Core Guilherme)", 1),
    ("renda extra apenas 27", "Renda Extra (Core Guilherme)", 1),
    ("PDF apenas 15", "Formato + Preço (Core Guilherme)", 1),
    ("PDF apenas 17", "Formato + Preço (Core Guilherme)", 1),
    ("PDF apenas 19", "Formato + Preço (Core Guilherme)", 1),
    ("artesanato apenas 10", "Artesanato & DIY (Core Guilherme)", 1),
    ("atividades prontas apenas 10", "Dinâmicas & Atividades (Core Guilherme)", 1),
    ("dinâmicas prontas", "Dinâmicas & Atividades (Core Guilherme)", 1),
    # Prioridade 2: Subnichos de Dinâmicas fora do escolar infantil (ensinados nos Vídeos 1, 2 e 5)
    ("dinâmicas treinamento", "Capacitação & Corporativo", 2),
    ("dinâmicas segurança do trabalho", "Capacitação & Corporativo", 2),
    ("dinâmicas idosos", "Saúde, Terapia & Terceira Idade", 2),
    ("dinâmicas TDAH", "Neurodivergência & Educação Especial", 2),
    ("dinâmicas autismo", "Neurodivergência & Educação Especial", 2),
    ("dinâmicas células", "Religião & Comunidade", 2),
    ("dinâmicas catequese", "Religião & Comunidade", 2),
    ("brigada de incêndio material", "Capacitação & Corporativo", 2),
    ("NR 35 treinamento", "Capacitação & Corporativo", 2),
    ("primeiros socorros apostila", "Capacitação & Corporativo", 2),
    ("CIPA dinâmicas", "Capacitação & Corporativo", 2),
    # Prioridade 2: Fórmulas de entregável digital low ticket em múltiplos nichos
    ("apostila apenas 10", "Formato + Preço Expandido", 2),
    ("pack apenas 10", "Formato + Preço Expandido", 2),
    ("kit apenas 10", "Formato + Preço Expandido", 2),
    ("guia apenas 10", "Formato + Preço Expandido", 2),
    ("planilha apenas 10", "Produtividade & Finanças", 2),
    ("acesso vitalício R$ 10", "Formato + Preço Expandido", 2),
    ("acesso imediato R$ 9,90", "Formato + Preço Expandido", 2),
    ("bônus exclusivos R$ 10", "Formato + Preço Expandido", 2),
    # Prioridade 3: Nichos variados e pouco explorados (Artesanato, Gastronomia, Religião, Pets, Música, Agro, Casa)
    ("crochê receitas PDF", "Artesanato & DIY", 3),
    ("amigurumi receitas apenas", "Artesanato & DIY", 3),
    ("moldes prontos PDF", "Artesanato & DIY", 3),
    ("sabonete artesanal receitas", "Artesanato & Renda Extra", 3),
    ("velas aromáticas apostila", "Artesanato & Renda Extra", 3),
    ("confeitaria receitas apenas 10", "Gastronomia & Renda Extra", 3),
    ("marmitas fit cardápio PDF", "Saúde & Gastronomia", 3),
    ("airfryer receitas PDF", "Gastronomia Prática", 3),
    ("pães artesanais apostila", "Gastronomia Prática", 3),
    ("esboços de pregação PDF", "Religião & Estudos Bíblicos", 3),
    ("estudo bíblico apenas 10", "Religião & Estudos Bíblicos", 3),
    ("devocional PDF", "Religião & Estudos Bíblicos", 3),
    ("audiobook apenas 10", "Acervos & Desenvolvimento", 3),
    ("resumos de livros PDF", "Acervos & Desenvolvimento", 3),
    ("simulados comentados PDF", "Concursos & Provas", 3),
    ("redação modelos prontos", "Educação & Vestibular", 3),
    ("adestramento cães guia", "Pets & Animais", 3),
    ("alimentação natural cães receitas", "Pets & Animais", 3),
    ("horta em casa guia PDF", "Jardinagem & Agro", 3),
    ("orquídeas cultivo guia", "Jardinagem & Agro", 3),
    ("marcenaria projetos PDF", "Hobbies & DIY Masculino", 3),
    ("cifras simplificadas PDF", "Música & Instrumentos", 3),
    ("violão iniciante apostila", "Música & Instrumentos", 3),
    ("treino em casa ficha PDF", "Fitness & Bem-Estar", 3),
    ("calistenia guia PDF", "Fitness & Bem-Estar", 3),
    ("papelaria personalizada molde", "Papelaria & Festas", 3),
    ("jogos pedagógicos imprimir", "Educação & Família", 3),
    ("rotina infantil quadro imprimir", "Maternidade & Família", 3),
]

CHECKOUT_PATTERNS: dict[str, str] = {
    "cakto": r"cakto\.com\.br",
    "kiwify": r"kiwify\.com\.br",
    "hotmart": r"hotmart\.com",
    "kirvano": r"kirvano\.com",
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
    "lowify": r"lowify\.com\.br",
    "wiven": r"wiven\.com\.br",
    "payt": r"payt\.com\.br",
    "wiapy": r"wiapy\.com",
}

CAPTCHA_INDICATORS = (
    "cf-turnstile",
    "Verify you are human",
    "Just a moment...",
    "g-recaptcha",
    "hcaptcha",
    "Attention Required! | Cloudflare",
)


def now_br() -> datetime:
    return datetime.now(TZ_BR)


def iso_now() -> str:
    return now_br().isoformat(timespec="seconds")


def today_str() -> str:
    return now_br().strftime("%Y-%m-%d")


def get_time_window_mode(dt: datetime | None = None) -> dict[str, Any]:
    dt = dt or now_br()
    h = dt.hour
    if 12 <= h < 17:
        return {
            "mode": "GOLD_WINDOW",
            "hour": h,
            "note": "Janela ideal (12h-17h, Vídeo 5): campanhas diárias ativas em força máxima.",
            "is_night_pause_window": False,
        }
    if h >= 22 or h < 5:
        return {
            "mode": "NIGHT_CAUTION",
            "hour": h,
            "note": "Janela noturna (22h-05h, Vídeo 5): quedas aparentes de anúncios ativos NÃO devem ser tratadas como desaceleração/morte.",
            "is_night_pause_window": True,
        }
    return {
        "mode": "STANDARD_WINDOW",
        "hour": h,
        "note": "Janela diurna padrão fora do pico 12h-17h.",
        "is_night_pause_window": False,
    }


def ensure_dirs() -> None:
    for d in (DATA_DIR, REPORTS_DIR, ALERTS_DIR, DAILY_DIR, LOGS_DIR):
        d.mkdir(parents=True, exist_ok=True)


def slugify(value: str, max_len: int = 55) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (value or "").lower()).strip("-")
    return (s[:max_len].rstrip("-")) or "oferta"


def normalize_url(raw_url: str | None) -> str:
    if not raw_url:
        return ""
    raw_url = raw_url.strip()
    if not raw_url:
        return ""
    if not raw_url.startswith(("http://", "https://")):
        raw_url = "https://" + raw_url
    parsed = urlparse(raw_url)
    host = (parsed.hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    # Remove tracking query params for deduplication
    q = parse_qs(parsed.query)
    clean_q = {
        k: v
        for k, v in q.items()
        if not k.lower().startswith(("utm_", "fbclid", "gclid", "src", "sck", "ref"))
    }
    query_str = "&".join(f"{k}={v[0]}" for k, v in sorted(clean_q.items()) if v)
    path = parsed.path.rstrip("/") or ""
    return urlunparse(("https", host, path, "", query_str, ""))


def compute_offer_key(
    advertiser_name: str,
    page_id: str | None,
    sales_page_url: str | None,
) -> str:
    norm_url = normalize_url(sales_page_url)
    parsed = urlparse(norm_url) if norm_url else None
    domain_path = f"{parsed.hostname or ''}{parsed.path or ''}".lower() if parsed else ""
    adv_key = (page_id or "").strip() or slugify(advertiser_name, 80)
    # Se temos domínio próprio de landing page (não genérico de linktree/facebook), ele deduplica mesmo se trocar de página!
    if domain_path and not any(
        g in domain_path
        for g in ("facebook.com", "instagram.com", "wa.me", "whatsapp.com", "linktr.ee", "bit.ly")
    ):
        raw = f"lp::{domain_path}"
    else:
        raw = f"adv::{adv_key}::lp::{domain_path}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:20]


def meta_ad_library_url_for_keyword(keyword: str) -> str:
    q = quote_plus(keyword)
    return (
        "https://www.facebook.com/ads/library/"
        f"?active_status=active&ad_type=all&country=BR&is_targeted_country=false&media_type=all&q={q}&search_type=keyword_unordered"
    )


def meta_ad_library_url_for_page(page_id: str | None, advertiser_name: str) -> str:
    if page_id and page_id.strip().isdigit():
        return (
            "https://www.facebook.com/ads/library/"
            f"?active_status=active&ad_type=all&country=BR&is_targeted_country=false&media_type=all&search_type=page&view_all_page_id={page_id.strip()}"
        )
    q = quote_plus(advertiser_name)
    return (
        "https://www.facebook.com/ads/library/"
        f"?active_status=active&ad_type=all&country=BR&is_targeted_country=false&media_type=all&q={q}&search_type=keyword_unordered"
    )


def get_conn() -> sqlite3.Connection:
    ensure_dirs()
    conn = sqlite3.connect(str(DB_PATH), timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    return conn


def init_db(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS keywords (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            keyword TEXT NOT NULL UNIQUE,
            niche_family TEXT NOT NULL,
            priority INTEGER NOT NULL DEFAULT 2,
            runs_count INTEGER NOT NULL DEFAULT 0,
            offers_found_count INTEGER NOT NULL DEFAULT 0,
            last_used_at TEXT,
            active INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS execution_runs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            run_type TEXT NOT NULL,
            started_at TEXT NOT NULL,
            finished_at TEXT,
            status TEXT NOT NULL,
            time_window_mode TEXT NOT NULL,
            recovered_from_run_id INTEGER,
            keywords_assigned_json TEXT,
            offers_monitored_count INTEGER NOT NULL DEFAULT 0,
            new_offers_count INTEGER NOT NULL DEFAULT 0,
            alerts_triggered_count INTEGER NOT NULL DEFAULT 0,
            notes TEXT
        );

        CREATE TABLE IF NOT EXISTS offers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            offer_key TEXT NOT NULL UNIQUE,
            offer_name TEXT NOT NULL,
            niche TEXT NOT NULL,
            subniche TEXT,
            advertiser_name TEXT NOT NULL,
            page_id TEXT,
            ad_library_url TEXT NOT NULL,
            sales_page_url TEXT,
            normalized_sales_url TEXT,
            checkout_platform TEXT,
            funnel_type TEXT NOT NULL DEFAULT 'landing_page',
            has_real_expert_face INTEGER NOT NULL DEFAULT 0,

            -- Preços
            price_front REAL,
            price_premium REAL,
            price_display TEXT,

            -- Estado atual de anúncios e veiculação
            active_ads_count INTEGER NOT NULL DEFAULT 0,
            keyword_card_ads_count INTEGER NOT NULL DEFAULT 0,
            oldest_ad_start_date TEXT,
            newest_ad_start_date TEXT,
            days_running INTEGER NOT NULL DEFAULT 0,
            video_ads_count INTEGER NOT NULL DEFAULT 0,
            image_ads_count INTEGER NOT NULL DEFAULT 0,

            -- Análise aprofundada (Seção 5)
            product_summary TEXT,
            target_audience TEXT,
            main_pain TEXT,
            consumer_desire TEXT,
            commercial_promise TEXT,
            creatives_analysis TEXT,
            copy_analysis TEXT,
            vsl_analysis TEXT,
            sales_page_structure TEXT,
            has_mockup INTEGER NOT NULL DEFAULT 0,
            has_vsl INTEGER NOT NULL DEFAULT 0,
            has_testimonials INTEGER NOT NULL DEFAULT 0,
            has_visual_bonuses INTEGER NOT NULL DEFAULT 0,
            has_two_plans INTEGER NOT NULL DEFAULT 0,
            has_upgrade_popup INTEGER NOT NULL DEFAULT 0,
            differentials TEXT,
            competitors_json TEXT,
            competition_level TEXT,
            saturation_analysis TEXT,
            seasonality TEXT,
            production_ease TEXT,
            production_ease_score INTEGER NOT NULL DEFAULT 8,
            competition_pivot_score INTEGER NOT NULL DEFAULT 7,
            scale_evidence TEXT,
            risks_identified TEXT,
            differentiation_suggestions TEXT,
            adjacent_subniches_4_to_6 TEXT,
            discard_or_saturation_reason TEXT,

            -- Pontuação (0-100) e Classificação (7 categorias)
            score_total INTEGER NOT NULL DEFAULT 0,
            score_breakdown_json TEXT,
            category TEXT NOT NULL DEFAULT 'Descoberta recente',

            -- Controle de monitoramento de 3 a 5 dias
            discovered_at TEXT NOT NULL,
            discovered_keyword TEXT,
            last_checked_at TEXT NOT NULL,
            last_checked_date TEXT NOT NULL,
            monitoring_days_count INTEGER NOT NULL DEFAULT 1,
            monitoring_target_days INTEGER NOT NULL DEFAULT 5,
            snapshots_count INTEGER NOT NULL DEFAULT 1,
            latest_page_hash TEXT,
            last_alert_fingerprint TEXT,
            last_alert_sent_at TEXT
        );

        CREATE TABLE IF NOT EXISTS offer_snapshots (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            offer_id INTEGER NOT NULL REFERENCES offers(id) ON DELETE CASCADE,
            run_id INTEGER,
            captured_at TEXT NOT NULL,
            captured_date TEXT NOT NULL,
            time_window_mode TEXT NOT NULL,
            active_ads_count INTEGER NOT NULL,
            new_ads_published INTEGER NOT NULL DEFAULT 0,
            deactivated_ads INTEGER NOT NULL DEFAULT 0,
            net_ads_delta INTEGER NOT NULL DEFAULT 0,
            video_ads_count INTEGER NOT NULL DEFAULT 0,
            image_ads_count INTEGER NOT NULL DEFAULT 0,
            creative_variations_note TEXT,
            days_running INTEGER NOT NULL DEFAULT 0,
            price_front REAL,
            price_premium REAL,
            price_display TEXT,
            competitors_note TEXT,
            page_hash TEXT,
            sales_page_changes TEXT,
            commercial_strategy_changes TEXT,
            scale_or_slowdown_signal TEXT,
            score_total INTEGER NOT NULL,
            category TEXT NOT NULL,
            ad_archive_ids_json TEXT
        );

        CREATE TABLE IF NOT EXISTS alerts_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            offer_id INTEGER NOT NULL REFERENCES offers(id) ON DELETE CASCADE,
            alert_type TEXT NOT NULL,
            fingerprint TEXT NOT NULL,
            score_total INTEGER NOT NULL,
            category TEXT NOT NULL,
            report_path TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        """
    )
    now = iso_now()
    for kw, fam, prio in SEED_KEYWORDS:
        conn.execute(
            """
            INSERT OR IGNORE INTO keywords (keyword, niche_family, priority, created_at)
            VALUES (?, ?, ?, ?)
            """,
            (kw, fam, prio, now),
        )
    conn.commit()


def score_and_classify(
    data: dict[str, Any],
    existing: sqlite3.Row | None,
    snapshots_history: list[sqlite3.Row],
    is_night_window: bool,
) -> tuple[int, dict[str, Any], str, str]:
    """
    Calcula pontuação de 0 a 100 e define a categoria oficial entre as 7,
    seguindo estritamente o Manual Operacional (Metodologia Guilherme Ferreira).
    """
    has_expert_face = bool(data.get("has_real_expert_face", False))
    funnel_type = (data.get("funnel_type") or "landing_page").lower().strip()
    price_front = data.get("price_front")
    active_ads = int(data.get("active_ads_count") or 0)
    days_running = int(data.get("days_running") or 0)
    competitors = data.get("competitors") or []
    if isinstance(competitors, str):
        try:
            competitors = json.loads(competitors)
        except Exception:
            competitors = [competitors] if competitors.strip() else []

    # 1. Filtros Eliminatórios do Guilherme
    discard_reasons: list[str] = []
    if has_expert_face:
        discard_reasons.append("Depende de expert/rosto real com autoridade própria (Vídeos 3, 5 e 6).")
    if funnel_type in ("whatsapp", "quiz", "ecommerce", "physical", "other_invalid"):
        discard_reasons.append(f"Funil incompatível com a metodologia ('{funnel_type}'; foco 100% em Landing Page direta — Vídeos 5 e 6).")
    if price_front is not None and float(price_front) > 97.0:
        discard_reasons.append(f"Ticket de entrada (R$ {float(price_front):.2f}) acima do teto Low Ticket de R$ 97 (Vídeo 6).")
    if existing and active_ads == 0 and not is_night_window:
        discard_reasons.append("Todos os anúncios foram desativados fora da janela noturna.")

    if discard_reasons:
        breakdown = {
            "A_volume_anuncios": 0,
            "B_tempo_veiculacao": 0,
            "C_evolucao_e_criativos": 0,
            "D_pagina_ticket_checkout": 0,
            "E_concorrencia_pivotagem": 0,
            "F_facilidade_producao": 0,
            "eliminated": True,
            "reasons": discard_reasons,
        }
        return 0, breakdown, "Descartada", " | ".join(discard_reasons)

    # Pilar A: Volume de Anúncios na Página (0 a 25) — Vídeo 5 (15-40 ideal) e Vídeo 6 (>=10)
    if 15 <= active_ads <= 40:
        s_ads = 25
    elif 10 <= active_ads <= 14:
        s_ads = 18
    elif 41 <= active_ads <= 79:
        s_ads = 15
    elif 3 <= active_ads <= 9:
        s_ads = 10
    elif active_ads >= 80:
        s_ads = 5
    elif active_ads >= 1:
        s_ads = 2
    else:
        s_ads = 0

    # Calcular idade do criativo mais recente (renovação ativa estilo Vídeo 2 - Caroline Machado)
    newest_age_days = None
    newest_str = data.get("newest_ad_start_date")
    if newest_str:
        try:
            dt_new = datetime.strptime(str(newest_str)[:10], "%Y-%m-%d").date()
            newest_age_days = max(0, (now_br().date() - dt_new).days)
        except Exception:
            newest_age_days = None
    has_recent_renewal = newest_age_days is not None and newest_age_days <= 14

    # Pilar B: Tempo de Veiculação / Ciclo de Vida (0 a 20) — Vídeos 2, 3, 5 e 6
    if 10 <= days_running <= 30:
        s_days = 20
    elif 7 <= days_running <= 9:
        s_days = 16
    elif 31 <= days_running <= 59:
        s_days = 12
    elif 3 <= days_running <= 6:
        s_days = 8
    elif 0 <= days_running < 3:
        s_days = 3
    elif 60 <= days_running < 120 and has_recent_renewal:
        # Caso Caroline Machado (Vídeo 2): tem criativo legado de 60-119d, mas está subindo criativos novos (<14d) -> modelável via Pivotagem 4º-6º
        s_days = 8
    else:
        s_days = 0  # >= 120 dias ou >= 60 dias sem renovação recente = ciclo esgotado

    # Pilar C: Evolução no Monitoramento (3-5 dias) & Mix de Criativos (0 a 20)
    distinct_dates = {row["captured_date"] for row in snapshots_history}
    distinct_dates.add(today_str())
    days_observed = len(distinct_dates)

    video_ads = int(data.get("video_ads_count") or 0)
    image_ads = int(data.get("image_ads_count") or 0)
    has_andromeda_mix = (video_ads > 0 and image_ads > 0) or (video_ads >= 3)

    if days_observed == 1:
        # Trava prudencial no 1º snapshot: máximo 8/20 (se já tem >7 dias comprovados na Meta + mix, ganha 8; se recém-subida, 4-6)
        base_c = 6 if days_running >= 7 else 4
        if has_andromeda_mix:
            base_c += 2
        s_evol = min(8, base_c)
    else:
        first_ads = int(snapshots_history[0]["active_ads_count"]) if snapshots_history else active_ads
        prev_ads = int(snapshots_history[-1]["active_ads_count"]) if snapshots_history else active_ads
        net_vs_first = active_ads - first_ads
        net_vs_prev = active_ads - prev_ads

        if net_vs_prev < -5 and not is_night_window and active_ads < 10:
            s_evol = 3
        elif days_observed >= 3:
            if active_ads >= 10 and net_vs_first >= -2:
                s_evol = 18 + (2 if has_andromeda_mix else 0)
            elif net_vs_first > 0:
                s_evol = 16 + (2 if has_andromeda_mix else 0)
            else:
                s_evol = 11
        else:  # 2 dias observados
            if active_ads >= 10 and net_vs_first >= 0:
                s_evol = 13 + (2 if has_andromeda_mix else 0)
            else:
                s_evol = 10 + (1 if has_andromeda_mix else 0)
        s_evol = min(20, max(0, s_evol))

    # Pilar D: Estrutura Comercial, Página de Vendas & Ticket (0 a 15)
    s_ticket = 0
    pf = float(price_front) if price_front is not None else None
    pp = float(data["price_premium"]) if data.get("price_premium") is not None else None
    has_two_plans = bool(data.get("has_two_plans")) or (pf is not None and pp is not None and pp > pf)
    if pf is not None:
        if 8.0 <= pf <= 15.90 and has_two_plans and pp is not None and 16.90 <= pp <= 39.90:
            s_ticket = 5  # Estrutura exata R$ 10 + R$ 19,90-29,90
        elif 8.0 <= pf <= 37.90:
            s_ticket = 4
        elif pf <= 67.0:
            s_ticket = 3
        elif pf <= 97.0:
            s_ticket = 2
    else:
        s_ticket = 2

    s_visual = 4 if (data.get("has_mockup") or data.get("has_vsl")) else 2
    s_proof_bonus = (2 if data.get("has_testimonials") else 0) + (2 if data.get("has_visual_bonuses") else 0)
    s_checkout = 2 if (data.get("checkout_platform") and data.get("checkout_platform") != "desconhecido") else 1
    s_page = min(15, s_ticket + s_visual + s_proof_bonus + s_checkout)

    # Pilar E: Concorrência & Espaço para Modelagem 4º-6º / Novo Ângulo (0 a 10)
    s_comp = int(data.get("competition_pivot_score") if data.get("competition_pivot_score") is not None else 7)
    s_comp = min(10, max(0, s_comp))

    # Pilar F: Facilidade de Produção de Entregável Original Sem Rosto (0 a 10)
    s_prod = int(data.get("production_ease_score") if data.get("production_ease_score") is not None else 8)
    s_prod = min(10, max(0, s_prod))

    total = s_ads + s_days + s_evol + s_page + s_comp + s_prod

    breakdown = {
        "A_volume_anuncios": s_ads,
        "B_tempo_veiculacao": s_days,
        "C_evolucao_e_criativos": s_evol,
        "D_pagina_ticket_checkout": s_page,
        "E_concorrencia_pivotagem": s_comp,
        "F_facilidade_producao": s_prod,
        "days_observed_in_radar": days_observed,
        "eliminated": False,
    }

    # 2. Verificação de Saturação (Vídeos 2, 3 e 5)
    sat_reasons: list[str] = []
    if days_running >= 120:
        sat_reasons.append(
            f"Anúncio mais antigo ativo há {days_running} dias (>= 120 dias, Vídeo 2): oferta amplamente explorada; usar apenas como referência para pivotar subnichos 4º ao 6º."
        )
    elif days_running >= 60 and not has_recent_renewal:
        sat_reasons.append(
            f"Tempo de veiculação ({days_running} dias) acima de 60 dias sem renovação recente de criativos nos últimos 14 dias (Vídeo 5)."
        )
    if active_ads >= 85:
        sat_reasons.append(
            f"Player com {active_ads} anúncios ativos domina o leilão direto neste subnicho (Vídeo 5 — útil apenas como matriz para pivotar subnichos 4º ao 6º)."
        )
    if len(competitors) >= 3 and str(data.get("competition_level", "")).lower() in ("alta", "saturada", "muito alta"):
        sat_reasons.append("Múltiplos clones diretos disputando a mesma promessa no subnicho.")

    if sat_reasons:
        return total, breakdown, "Saturada", " | ".join(sat_reasons)

    # 3. Classificação Evolutiva nas Demais Categorias
    # Regra estrita: somente após cumprir >= 3 dias de monitoramento real sobe para escala/recomendada
    if days_observed >= 3:
        if total >= 82 and active_ads >= 12 and 7 <= days_running < 120:
            category = "Recomendada para teste"
        elif total >= 75 and active_ads >= 10 and days_running >= 7:
            category = "Com indícios de escala"
        elif total >= 65 and active_ads >= 6:
            category = "Promissora"
        else:
            category = "Em monitoramento"
    else:
        if total >= 65 and active_ads >= 6:
            category = "Promissora"
        elif days_observed >= 2:
            category = "Em monitoramento"
        else:
            category = "Descoberta recente"

    return total, breakdown, category, ""


def inspect_sales_page(url: str, timeout: int = 15) -> dict[str, Any]:
    """
    Inspeciona página de vendas pública via HTTP simples (sem burlar bloqueios,
    CAPTCHAs ou proteções anti-bot). Extrai título, preços, checkout, VSL/mockup,
    prova social, bônus e hash de conteúdo para detectar mudanças entre dias.
    """
    norm = normalize_url(url)
    result: dict[str, Any] = {
        "input_url": url,
        "normalized_url": norm,
        "reachable": False,
        "status_code": None,
        "gated_or_blocked": False,
        "title": "",
        "h1_list": [],
        "prices_found": [],
        "price_front_guess": None,
        "price_premium_guess": None,
        "has_two_plans": False,
        "checkout_platform": "desconhecido",
        "checkout_links": [],
        "funnel_type": "landing_page",
        "has_vsl": False,
        "has_mockup": False,
        "has_testimonials": False,
        "has_visual_bonuses": False,
        "word_count": 0,
        "page_hash": "",
    }
    if not norm:
        return result

    low_url = norm.lower()
    if any(w in low_url for w in ("wa.me/", "api.whatsapp.com", "whatsapp.com")):
        result["funnel_type"] = "whatsapp"
        return result

    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "pt-BR,pt;q=0.9,en-US;q=0.8",
    }
    try:
        resp = requests.get(norm, headers=headers, timeout=timeout, allow_redirects=True)
        result["status_code"] = resp.status_code
        result["normalized_url"] = normalize_url(resp.url)
        body = resp.text or ""
    except Exception as exc:
        result["error"] = str(exc)
        return result

    if resp.status_code in (401, 403, 429, 503) or any(ind in body for ind in CAPTCHA_INDICATORS):
        result["gated_or_blocked"] = True
        return result

    result["reachable"] = resp.status_code == 200

    # Extrair título e H1/H2
    m_title = re.search(r"<title[^>]*>(.*?)</title>", body, flags=re.I | re.S)
    if m_title:
        result["title"] = html.unescape(re.sub(r"\s+", " ", m_title.group(1))).strip()

    h1s = re.findall(r"<h[12][^>]*>(.*?)</h[12]>", body, flags=re.I | re.S)
    clean_h1s = []
    for h in h1s[:10]:
        txt = html.unescape(re.sub(r"<[^>]+>", " ", h))
        txt = re.sub(r"\s+", " ", txt).strip()
        if txt and txt not in clean_h1s:
            clean_h1s.append(txt)
    result["h1_list"] = clean_h1s

    # Detectar links de checkout e WhatsApp
    hrefs = re.findall(r'href=["\']([^"\']+)["\']', body, flags=re.I)
    whatsapp_links = [u for u in hrefs if any(w in u.lower() for w in ("wa.me/", "api.whatsapp.com"))]
    checkout_links = []
    detected_platform = "desconhecido"
    for name, pat in CHECKOUT_PATTERNS.items():
        matches = [u for u in hrefs if re.search(pat, u, flags=re.I)]
        if matches or re.search(pat, body, flags=re.I):
            detected_platform = name
            checkout_links.extend(matches[:5])
            break

    result["checkout_platform"] = detected_platform
    result["checkout_links"] = list(dict.fromkeys(checkout_links))[:6]

    # Limpar texto visível
    visible = re.sub(r"<(script|style|noscript)[^>]*>.*?</\1>", " ", body, flags=re.I | re.S)
    visible_text = html.unescape(re.sub(r"<[^>]+>", " ", visible))
    visible_text = re.sub(r"\s+", " ", visible_text).strip()
    low_txt = visible_text.lower()
    result["word_count"] = len(visible_text.split())

    # Detectar Quiz ou WhatsApp puro
    if whatsapp_links and not checkout_links and detected_platform == "desconhecido":
        result["funnel_type"] = "whatsapp"
    elif any(q in low_url for q in ("/quiz", "inlead.digital", "xquiz")) or (
        result["word_count"] < 140 and "pergunta 1" in low_txt
    ):
        result["funnel_type"] = "quiz"

    # Preços em R$
    raw_prices = re.findall(r"R\$\s*(\d{1,3}(?:[.,]\d{2})?)", visible_text, flags=re.I)
    vals = sorted(
        {
            round(float(p.replace(".", "").replace(",", ".")) if "," in p else float(p), 2)
            for p in raw_prices
            if 5.0 <= (float(p.replace(".", "").replace(",", ".")) if "," in p else float(p)) <= 297.0
        }
    )
    result["prices_found"] = vals
    low_vals = [v for v in vals if 7.0 <= v <= 97.0]
    if low_vals:
        result["price_front_guess"] = low_vals[0]
        higher = [v for v in low_vals if v >= low_vals[0] + 5.0 and v <= 67.0]
        if higher:
            result["price_premium_guess"] = higher[0]
            result["has_two_plans"] = True

    # Sinais estruturais da página (Mockup, VSL, Bônus, Depoimentos)
    result["has_vsl"] = bool(
        re.search(
            r"(<video\b|converteai\.net|vturb|pandavideo|scripts\.converteai|player\.vimeo|youtube\.com/embed)",
            body,
            flags=re.I,
        )
    )
    result["has_mockup"] = bool(re.search(r"\.(webp|png|jpg|jpeg)", body, flags=re.I))
    result["has_testimonials"] = any(
        k in low_txt
        for k in ("depoimento", "quem comprou", "o que dizem", "clientes satisfeitos", "avaliações", "dizendo sobre")
    )
    result["has_visual_bonuses"] = any(
        k in low_txt for k in ("bônus 1", "bônus #1", "bônus exclusivo", "bônus grátis", "levar de bônus", "bônus:")
    )

    # Hash estável do texto visível (normalizando contadores dinâmicos) para detectar alterações reais
    stable_txt = re.sub(r"\b\d{1,2}:\d{2}(:\d{2})?\b", "", low_txt)
    result["page_hash"] = hashlib.sha256(stable_txt.encode("utf-8")).hexdigest()[:16]
    result["text_excerpt"] = visible_text[:1500]
    return result


def cmd_start_run(args: argparse.Namespace) -> int:
    conn = get_conn()
    init_db(conn)
    now_dt = now_br()
    win = get_time_window_mode(now_dt)

    # Recuperação de falhas: verificar se há run anterior travado em 'running'
    stale = conn.execute(
        "SELECT id, started_at, keywords_assigned_json FROM execution_runs WHERE status = 'running' ORDER BY id DESC LIMIT 1"
    ).fetchone()
    recovered_id = None
    recovered_keywords: list[str] = []
    if stale:
        recovered_id = int(stale["id"])
        conn.execute(
            "UPDATE execution_runs SET status = 'interrupted_recovered', finished_at = ?, notes = COALESCE(notes,'') || ' [Recuperado automaticamente pelo ciclo seguinte]' WHERE id = ?",
            (iso_now(), recovered_id),
        )
        try:
            recovered_keywords = json.loads(stale["keywords_assigned_json"] or "[]")
        except Exception:
            recovered_keywords = []

    # 1. Selecionar ofertas em acompanhamento ativo (janela de 3 a 5 dias consecutivos)
    # Priorizando as que ainda não tiveram snapshot hoje ou que não são checadas há >= 6 horas
    today = today_str()
    six_hours_ago = (now_dt - timedelta(hours=6)).isoformat(timespec="seconds")
    monitored_rows = conn.execute(
        """
        SELECT id, offer_name, niche, advertiser_name, page_id, ad_library_url, sales_page_url,
               active_ads_count, days_running, price_display, score_total, category,
               monitoring_days_count, monitoring_target_days, last_checked_date, last_checked_at
        FROM offers
        WHERE category IN ('Descoberta recente', 'Em monitoramento', 'Promissora', 'Com indícios de escala', 'Recomendada para teste')
          AND monitoring_days_count <= monitoring_target_days
          AND (last_checked_date < ? OR last_checked_at <= ?)
        ORDER BY
          CASE WHEN last_checked_date < ? THEN 0 ELSE 1 END ASC,
          score_total DESC
        LIMIT ?
        """,
        (today, six_hours_ago, today, args.max_monitor),
    ).fetchall()

    # 2. Sortear próximas palavras-chave variando famílias de nicho (nunca repetindo as últimas usadas)
    kw_limit = args.keywords_count
    selected_keywords: list[dict[str, Any]] = []
    if recovered_keywords and CHECKPOINT_PATH.exists():
        try:
            cp = json.loads(CHECKPOINT_PATH.read_text(encoding="utf-8"))
            done_kws = set(cp.get("completed_keywords", []))
            pending = [k for k in recovered_keywords if k not in done_kws]
            for pk in pending[:kw_limit]:
                row = conn.execute("SELECT keyword, niche_family, priority, runs_count FROM keywords WHERE keyword = ?", (pk,)).fetchone()
                if row:
                    selected_keywords.append(dict(row))
        except Exception:
            pass

    if len(selected_keywords) < kw_limit:
        already = {k["keyword"] for k in selected_keywords}
        rows = conn.execute(
            """
            SELECT keyword, niche_family, priority, runs_count, last_used_at
            FROM keywords
            WHERE active = 1
            ORDER BY runs_count ASC, COALESCE(last_used_at, '') ASC, priority ASC, id ASC
            """
        ).fetchall()
        used_families: set[str] = {k["niche_family"] for k in selected_keywords}
        # Primeiro passe: garantir diversidade de famílias de nichos
        for r in rows:
            if len(selected_keywords) >= kw_limit:
                break
            if r["keyword"] in already:
                continue
            if r["niche_family"] not in used_families:
                selected_keywords.append(dict(r))
                already.add(r["keyword"])
                used_families.add(r["niche_family"])
        # Segundo passe: completar cota se necessário
        for r in rows:
            if len(selected_keywords) >= kw_limit:
                break
            if r["keyword"] not in already:
                selected_keywords.append(dict(r))
                already.add(r["keyword"])

    kw_names = [k["keyword"] for k in selected_keywords]
    for kw in kw_names:
        conn.execute(
            "UPDATE keywords SET runs_count = runs_count + 1, last_used_at = ? WHERE keyword = ?",
            (iso_now(), kw),
        )

    cur = conn.execute(
        """
        INSERT INTO execution_runs (
            run_type, started_at, status, time_window_mode, recovered_from_run_id, keywords_assigned_json
        ) VALUES (?, ?, 'running', ?, ?, ?)
        """,
        (args.run_type, iso_now(), win["mode"], recovered_id, json.dumps(kw_names, ensure_ascii=False)),
    )
    run_id = int(cur.lastrowid)
    conn.commit()

    for k in selected_keywords:
        k["ad_library_search_url"] = meta_ad_library_url_for_keyword(k["keyword"])

    checkpoint = {
        "run_id": run_id,
        "started_at": iso_now(),
        "assigned_keywords": kw_names,
        "completed_keywords": [],
        "monitored_offer_ids": [int(r["id"]) for r in monitored_rows],
    }
    CHECKPOINT_PATH.write_text(json.dumps(checkpoint, ensure_ascii=False, indent=2), encoding="utf-8")

    payload = {
        "run_id": run_id,
        "recovered_from_run_id": recovered_id,
        "timestamp": iso_now(),
        "time_window": win,
        "keywords_to_mine": selected_keywords,
        "offers_to_monitor": [dict(r) for r in monitored_rows],
    }
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


def format_alert_markdown(offer: sqlite3.Row, snapshots: list[sqlite3.Row]) -> str:
    breakdown = json.loads(offer["score_breakdown_json"] or "{}")
    competitors = json.loads(offer["competitors_json"] or "[]")
    comp_text = "\n".join(f"  - {c}" for c in competitors) if competitors else "  - Nenhum clone direto relevante identificado no subnicho específico até o momento."

    hist_lines = [
        "| Data/Hora | Janela | Ads Ativos | Novos | Desativados | Saldo | Dias Ativos | Preço | Categoria | Score |",
        "| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :--- | :--- | :---: |",
    ]
    for s in snapshots:
        delta_str = f"+{s['net_ads_delta']}" if s["net_ads_delta"] > 0 else str(s["net_ads_delta"])
        hist_lines.append(
            f"| `{s['captured_at'][:16]}` | `{s['time_window_mode']}` | **{s['active_ads_count']}** | "
            f"+{s['new_ads_published']} | -{s['deactivated_ads']} | `{delta_str}` | "
            f"{s['days_running']}d | {s['price_display'] or '-'} | {s['category']} | **{s['score_total']}/100** |"
        )

    rec_final = (
        "RECOMENDADA PARA MODELAGEM E TESTE IMEDIATO (CBO 1-1-10: 7 vídeos de ângulos distintos + 3 imagens, orçamento 10x Front = ~R$ 100), "
        "aplicando obrigatoriamente a diferenciação sugerida (nunca clonar literalmente)."
        if offer["category"] == "Recomendada para teste"
        else "MANTER EM MONITORAMENTO ATIVO / PRÉ-PREPARAÇÃO DE MODELAGEM — validar sustentação nos próximos snapshots antes de subir tráfego."
    )

    return f"""# ALERTA OFFER RADAR — OPORTUNIDADE DETECTADA ({offer['score_total']}/100)

- **Gerado em:** `{iso_now()}`
- **Classificação Atual:** **{offer['category']}**
- **Anunciante de Referência:** `{offer['advertiser_name']}` {f"(Page ID: `{offer['page_id']}`)" if offer['page_id'] else ""}

---

## 1. Identificação Comercial
- **Nome da Oferta:** {offer['offer_name']}
- **Nicho / Subnicho:** {offer['niche']}{f" — {offer['subniche']}" if offer['subniche'] else ""}
- **Preço (Ticket):** {offer['price_display'] or f"Front: R$ {offer['price_front'] or '?'}"}
- **Checkout Identificado:** `{offer['checkout_platform'] or 'Não identificado'}`
- **Pontuação Metodologia Guilherme:** **{offer['score_total']} / 100**
  - Volume de Anúncios (Zona Ouro 15–40): `{breakdown.get('A_volume_anuncios', 0)}/25` (`{offer['active_ads_count']}` anúncios ativos na página)
  - Tempo de Veiculação (Ciclo 60–90d): `{breakdown.get('B_tempo_veiculacao', 0)}/20` (`{offer['days_running']}` dias rodando)
  - Evolução & Mix de Criativos: `{breakdown.get('C_evolucao_e_criativos', 0)}/20` (`{offer['video_ads_count']}` vídeos / `{offer['image_ads_count']}` imagens)
  - Estrutura de Página, Ticket & Checkout: `{breakdown.get('D_pagina_ticket_checkout', 0)}/15`
  - Concorrência & Espaço 4º–6º Subnicho: `{breakdown.get('E_concorrencia_pivotagem', 0)}/10`
  - Facilidade de Produção Sem Rosto: `{breakdown.get('F_facilidade_producao', 0)}/10`
- **Link Direto da Biblioteca de Anúncios:** {offer['ad_library_url']}
- **Link da Página de Vendas:** {offer['sales_page_url'] or 'Não disponível'}

---

## 2. Histórico de Evolução no Offer Radar
{chr(10).join(hist_lines)}

---

## 3. Análise Profunda de Mercado e Estrutura
- **Produto & Entregável:** {offer['product_summary'] or '-'}
- **Público-Alvo:** {offer['target_audience'] or '-'}
- **Dor Principal Atacada:** {offer['main_pain'] or '-'}
- **Desejo do Consumidor:** {offer['consumer_desire'] or '-'}
- **Promessa Comercial:** {offer['commercial_promise'] or '-'}
- **Estrutura da Página & VSL:** {offer['sales_page_structure'] or '-'} | **VSL:** {offer['vsl_analysis'] or 'Usa Mockup / sem VSL longa'}
- **Sazonalidade:** {offer['seasonality'] or 'Perene (vende o ano inteiro)'}
- **Facilidade de Produção Original:** {offer['production_ease'] or '-'}

### Análise da Concorrência e Saturação
- **Nível de Concorrência:** `{offer['competition_level'] or 'Moderada/Baixa'}`
- **Saturação:** {offer['saturation_analysis'] or '-'}
- **Concorrentes Identificados:**
{comp_text}

### Análise da Copy
{offer['copy_analysis'] or '-'}

### Análise dos Criativos
{offer['creatives_analysis'] or '-'}

---

## 4. Tese de Investimento, Riscos e Diferenciação (Método Guilherme)

### Motivos pelos quais a oferta é promissora
{offer['scale_evidence'] or '-'}

### Riscos Identificados
{offer['risks_identified'] or '-'}

### Sugestões Práticas de Diferenciação (Zero Clonagem)
- **Estratégia de Ângulo & Melhoria de Oferta:** {offer['differentiation_suggestions'] or '-'}
- **Regra dos Subnichos Adjacentes (4º ao 6º para Oceano Azul):** {offer['adjacent_subniches_4_to_6'] or '-'}

---

## 5. Recomendação Final
**{rec_final}**
"""


def maybe_emit_alert(conn: sqlite3.Connection, offer_id: int, run_id: int | None) -> str | None:
    offer = conn.execute("SELECT * FROM offers WHERE id = ?", (offer_id,)).fetchone()
    if not offer:
        return None
    if offer["category"] not in ("Recomendada para teste", "Com indícios de escala") or int(offer["score_total"]) < 78:
        return None

    # Fingerprint de novidade: evita reenviar a mesma oferta sem mudança significativa de categoria, faixa de anúncios, preço ou página
    ads_bucket = int(offer["active_ads_count"]) // 5
    fp_raw = f"{offer['category']}|b{ads_bucket}|{offer['price_display']}|{offer['latest_page_hash']}|d{offer['monitoring_days_count']}"
    fp = hashlib.sha256(fp_raw.encode("utf-8")).hexdigest()[:16]
    if offer["last_alert_fingerprint"] == fp:
        return None

    snapshots = conn.execute(
        "SELECT * FROM offer_snapshots WHERE offer_id = ? ORDER BY id ASC", (offer_id,)
    ).fetchall()
    md = format_alert_markdown(offer, snapshots)
    fname = f"{now_br().strftime('%Y%m%d_%H%M%S')}_{slugify(offer['offer_name'])}_{offer['score_total']}pts.md"
    fpath = ALERTS_DIR / fname
    fpath.write_text(md, encoding="utf-8")

    conn.execute(
        "UPDATE offers SET last_alert_fingerprint = ?, last_alert_sent_at = ? WHERE id = ?",
        (fp, iso_now(), offer_id),
    )
    conn.execute(
        """
        INSERT INTO alerts_log (offer_id, alert_type, fingerprint, score_total, category, report_path, created_at)
        VALUES (?, 'IMMEDIATE_EXCEPTIONAL', ?, ?, ?, ?, ?)
        """,
        (offer_id, fp, int(offer["score_total"]), offer["category"], str(fpath), iso_now()),
    )
    if run_id:
        conn.execute(
            "UPDATE execution_runs SET alerts_triggered_count = alerts_triggered_count + 1 WHERE id = ?",
            (run_id,),
        )
    conn.commit()
    return str(fpath)


def upsert_single_offer(conn: sqlite3.Connection, payload: dict[str, Any], run_id: int | None) -> dict[str, Any]:
    win = get_time_window_mode()
    adv_name = (payload.get("advertiser_name") or "Anunciante Desconhecido").strip()
    page_id = str(payload.get("page_id") or "").strip() or None
    sales_url = payload.get("sales_page_url") or ""
    norm_sales_url = normalize_url(sales_url)
    offer_key = payload.get("offer_key") or compute_offer_key(adv_name, page_id, norm_sales_url)

    existing = conn.execute("SELECT * FROM offers WHERE offer_key = ?", (offer_key,)).fetchone()
    if not existing and page_id:
        existing = conn.execute(
            "SELECT * FROM offers WHERE page_id = ? AND normalized_sales_url = ?",
            (page_id, norm_sales_url),
        ).fetchone()

    prev_snapshots: list[sqlite3.Row] = []
    if existing:
        prev_snapshots = conn.execute(
            "SELECT * FROM offer_snapshots WHERE offer_id = ? ORDER BY id ASC",
            (int(existing["id"]),),
        ).fetchall()

    # Calcular dias rodando a partir de oldest_ad_start_date se days_running não vier preenchido
    days_running = payload.get("days_running")
    oldest_date_str = payload.get("oldest_ad_start_date")
    if days_running is None and oldest_date_str:
        try:
            dt_old = datetime.strptime(oldest_date_str[:10], "%Y-%m-%d").date()
            days_running = max(0, (now_br().date() - dt_old).days)
        except Exception:
            days_running = 0
    days_running = int(days_running or (existing["days_running"] if existing else 0))
    payload["days_running"] = days_running

    score_total, breakdown, category, reason = score_and_classify(
        payload, existing, prev_snapshots, win["is_night_pause_window"]
    )

    ad_lib_url = payload.get("ad_library_url") or meta_ad_library_url_for_page(page_id, adv_name)
    active_ads = int(payload.get("active_ads_count") or 0)
    price_front = payload.get("price_front")
    price_premium = payload.get("price_premium")
    price_display = payload.get("price_display")
    if not price_display:
        if price_front and price_premium:
            price_display = f"Básico R$ {float(price_front):.2f} | Completo R$ {float(price_premium):.2f}"
        elif price_front:
            price_display = f"R$ {float(price_front):.2f}"
        else:
            price_display = existing["price_display"] if existing else "Não informado"

    competitors = payload.get("competitors") or []
    if isinstance(competitors, str):
        competitors = [competitors]

    page_hash = payload.get("page_hash") or (existing["latest_page_hash"] if existing else "")
    today = today_str()
    now = iso_now()

    # Calcular deltas em relação ao último snapshot
    new_ads_pub = int(payload.get("new_ads_published") or 0)
    deact_ads = int(payload.get("deactivated_ads") or 0)
    net_delta = 0
    page_changes = payload.get("sales_page_changes") or "Captura inicial da página de vendas."
    strat_changes = payload.get("commercial_strategy_changes") or "Sem alterações registradas."
    scale_signal = payload.get("scale_or_slowdown_signal") or ""

    cur_ids = set(payload.get("ad_archive_ids") or [])

    if existing and prev_snapshots:
        last_snap = prev_snapshots[-1]
        prev_count = int(last_snap["active_ads_count"])
        net_delta = active_ads - prev_count
        prev_ids = set(json.loads(last_snap["ad_archive_ids_json"] or "[]"))
        if cur_ids and prev_ids:
            new_ads_pub = len(cur_ids - prev_ids)
            deact_ads = len(prev_ids - cur_ids)
        elif not payload.get("new_ads_published") and not payload.get("deactivated_ads"):
            if net_delta > 0:
                new_ads_pub = net_delta
            elif net_delta < 0:
                deact_ads = abs(net_delta)

        if page_hash and existing["latest_page_hash"] and page_hash != existing["latest_page_hash"]:
            page_changes = payload.get("sales_page_changes") or "Detectada alteração de conteúdo/copy na página de vendas (hash alterado)."
        elif existing[" sales_page_url"] if " sales_page_url" in existing.keys() else False:
            pass
        else:
            page_changes = payload.get("sales_page_changes") or "Sem alterações estruturais na página desde o último snapshot."

        if price_display != existing["price_display"]:
            strat_changes = f"Alteração de preço detectada: de '{existing['price_display']}' para '{price_display}'."

        if not scale_signal:
            if net_delta >= 5:
                scale_signal = f"Expansão de +{net_delta} anúncios ativos (possível novo lote CBO 1-1-10 em escala)."
            elif net_delta > 0:
                scale_signal = f"Crescimento líquido de +{net_delta} anúncios mantendo sustentação."
            elif net_delta == 0 and active_ads >= 10:
                scale_signal = f"Estabilidade consistente ({active_ads} anúncios mantidos ativos após corte diário)."
            elif net_delta < 0 and win["is_night_pause_window"]:
                scale_signal = f"Redução noturna ({net_delta} ads na janela 22h-05h — aguardar confirmação diurna)."
            elif net_delta < 0:
                scale_signal = f"Corte/desaceleração de {net_delta} anúncios (poda de criativos sem ROI ou perda de tração)."
    else:
        if not scale_signal:
            if 15 <= active_ads <= 40 and 10 <= days_running < 60:
                scale_signal = f"Capturada já na Zona Ouro do método Guilherme ({active_ads} anúncios ativos, {days_running} dias rodando)."
            elif active_ads >= 10 and days_running >= 7:
                scale_signal = f"Validação inicial observável ({active_ads} anúncios ativos há {days_running} dias)."
            else:
                scale_signal = "Descoberta inicial — requer 3 a 5 dias de monitoramento para separar teste CBO 1-1-10 de escala lucrativa."

    if existing:
        offer_id = int(existing["id"])
        distinct_dates = {s["captured_date"] for s in prev_snapshots} | {today}
        mon_days = len(distinct_dates)
        snaps_count = len(prev_snapshots) + 1
        conn.execute(
            """
            UPDATE offers SET
                offer_name = COALESCE(?, offer_name),
                niche = COALESCE(?, niche),
                subniche = COALESCE(?, subniche),
                advertiser_name = ?,
                page_id = COALESCE(?, page_id),
                ad_library_url = ?,
                sales_page_url = COALESCE(?, sales_page_url),
                normalized_sales_url = CASE WHEN ? != '' THEN ? ELSE normalized_sales_url END,
                checkout_platform = COALESCE(?, checkout_platform),
                funnel_type = COALESCE(?, funnel_type),
                has_real_expert_face = ?,
                price_front = COALESCE(?, price_front),
                price_premium = COALESCE(?, price_premium),
                price_display = ?,
                active_ads_count = ?,
                keyword_card_ads_count = COALESCE(?, keyword_card_ads_count),
                oldest_ad_start_date = COALESCE(?, oldest_ad_start_date),
                newest_ad_start_date = COALESCE(?, newest_ad_start_date),
                days_running = ?,
                video_ads_count = COALESCE(?, video_ads_count),
                image_ads_count = COALESCE(?, image_ads_count),
                product_summary = COALESCE(?, product_summary),
                target_audience = COALESCE(?, target_audience),
                main_pain = COALESCE(?, main_pain),
                consumer_desire = COALESCE(?, consumer_desire),
                commercial_promise = COALESCE(?, commercial_promise),
                creatives_analysis = COALESCE(?, creatives_analysis),
                copy_analysis = COALESCE(?, copy_analysis),
                vsl_analysis = COALESCE(?, vsl_analysis),
                sales_page_structure = COALESCE(?, sales_page_structure),
                has_mockup = ?,
                has_vsl = ?,
                has_testimonials = ?,
                has_visual_bonuses = ?,
                has_two_plans = ?,
                has_upgrade_popup = ?,
                differentials = COALESCE(?, differentials),
                competitors_json = ?,
                competition_level = COALESCE(?, competition_level),
                saturation_analysis = COALESCE(?, saturation_analysis),
                seasonality = COALESCE(?, seasonality),
                production_ease = COALESCE(?, production_ease),
                production_ease_score = ?,
                competition_pivot_score = ?,
                scale_evidence = COALESCE(?, scale_evidence),
                risks_identified = COALESCE(?, risks_identified),
                differentiation_suggestions = COALESCE(?, differentiation_suggestions),
                adjacent_subniches_4_to_6 = COALESCE(?, adjacent_subniches_4_to_6),
                discard_or_saturation_reason = ?,
                score_total = ?,
                score_breakdown_json = ?,
                category = ?,
                last_checked_at = ?,
                last_checked_date = ?,
                monitoring_days_count = ?,
                snapshots_count = ?,
                latest_page_hash = COALESCE(?, latest_page_hash)
            WHERE id = ?
            """,
            (
                payload.get("offer_name"),
                payload.get("niche"),
                payload.get("subniche"),
                adv_name,
                page_id,
                ad_lib_url,
                sales_url or None,
                norm_sales_url,
                norm_sales_url,
                payload.get("checkout_platform"),
                payload.get("funnel_type", existing["funnel_type"]),
                1 if payload.get("has_real_expert_face") else 0,
                price_front,
                price_premium,
                price_display,
                active_ads,
                payload.get("keyword_card_ads_count"),
                oldest_date_str,
                payload.get("newest_ad_start_date"),
                days_running,
                payload.get("video_ads_count"),
                payload.get("image_ads_count"),
                payload.get("product_summary"),
                payload.get("target_audience"),
                payload.get("main_pain"),
                payload.get("consumer_desire"),
                payload.get("commercial_promise"),
                payload.get("creatives_analysis"),
                payload.get("copy_analysis"),
                payload.get("vsl_analysis"),
                payload.get("sales_page_structure"),
                1 if payload.get("has_mockup", existing["has_mockup"]) else 0,
                1 if payload.get("has_vsl", existing["has_vsl"]) else 0,
                1 if payload.get("has_testimonials", existing["has_testimonials"]) else 0,
                1 if payload.get("has_visual_bonuses", existing["has_visual_bonuses"]) else 0,
                1 if payload.get("has_two_plans", existing["has_two_plans"]) else 0,
                1 if payload.get("has_upgrade_popup", existing["has_upgrade_popup"]) else 0,
                payload.get("differentials"),
                json.dumps(competitors, ensure_ascii=False),
                payload.get("competition_level"),
                payload.get("saturation_analysis"),
                payload.get("seasonality"),
                payload.get("production_ease"),
                int(payload.get("production_ease_score", existing["production_ease_score"])),
                int(payload.get("competition_pivot_score", existing["competition_pivot_score"])),
                payload.get("scale_evidence"),
                payload.get("risks_identified"),
                payload.get("differentiation_suggestions"),
                payload.get("adjacent_subniches_4_to_6"),
                reason,
                score_total,
                json.dumps(breakdown, ensure_ascii=False),
                category,
                now,
                today,
                mon_days,
                snaps_count,
                page_hash or None,
                offer_id,
            ),
        )
        is_new = False
    else:
        cur = conn.execute(
            """
            INSERT INTO offers (
                offer_key, offer_name, niche, subniche, advertiser_name, page_id,
                ad_library_url, sales_page_url, normalized_sales_url, checkout_platform,
                funnel_type, has_real_expert_face, price_front, price_premium, price_display,
                active_ads_count, keyword_card_ads_count, oldest_ad_start_date, newest_ad_start_date,
                days_running, video_ads_count, image_ads_count, product_summary, target_audience,
                main_pain, consumer_desire, commercial_promise, creatives_analysis, copy_analysis,
                vsl_analysis, sales_page_structure, has_mockup, has_vsl, has_testimonials,
                has_visual_bonuses, has_two_plans, has_upgrade_popup, differentials, competitors_json,
                competition_level, saturation_analysis, seasonality, production_ease,
                production_ease_score, competition_pivot_score, scale_evidence, risks_identified,
                differentiation_suggestions, adjacent_subniches_4_to_6, discard_or_saturation_reason,
                score_total, score_breakdown_json, category, discovered_at, discovered_keyword,
                last_checked_at, last_checked_date, monitoring_days_count, monitoring_target_days,
                snapshots_count, latest_page_hash
            ) VALUES (
                ?, ?, ?, ?, ?, ?,
                ?, ?, ?, ?,
                ?, ?, ?, ?, ?,
                ?, ?, ?, ?,
                ?, ?, ?, ?, ?,
                ?, ?, ?, ?, ?,
                ?, ?, ?, ?, ?,
                ?, ?, ?, ?, ?,
                ?, ?, ?, ?,
                ?, ?, ?, ?,
                ?, ?, ?,
                ?, ?, ?, ?, ?,
                ?, ?, 1, ?,
                1, ?
            )
            """,
            (
                offer_key,
                payload.get("offer_name") or f"Oferta {adv_name}",
                payload.get("niche") or "Geral Low Ticket",
                payload.get("subniche"),
                adv_name,
                page_id,
                ad_lib_url,
                sales_url or None,
                norm_sales_url,
                payload.get("checkout_platform") or "desconhecido",
                payload.get("funnel_type") or "landing_page",
                1 if payload.get("has_real_expert_face") else 0,
                price_front,
                price_premium,
                price_display,
                active_ads,
                int(payload.get("keyword_card_ads_count") or 0),
                oldest_date_str,
                payload.get("newest_ad_start_date"),
                days_running,
                int(payload.get("video_ads_count") or 0),
                int(payload.get("image_ads_count") or 0),
                payload.get("product_summary"),
                payload.get("target_audience"),
                payload.get("main_pain"),
                payload.get("consumer_desire"),
                payload.get("commercial_promise"),
                payload.get("creatives_analysis"),
                payload.get("copy_analysis"),
                payload.get("vsl_analysis"),
                payload.get("sales_page_structure"),
                1 if payload.get("has_mockup") else 0,
                1 if payload.get("has_vsl") else 0,
                1 if payload.get("has_testimonials") else 0,
                1 if payload.get("has_visual_bonuses") else 0,
                1 if payload.get("has_two_plans") else 0,
                1 if payload.get("has_upgrade_popup") else 0,
                payload.get("differentials"),
                json.dumps(competitors, ensure_ascii=False),
                payload.get("competition_level"),
                payload.get("saturation_analysis"),
                payload.get("seasonality") or "Perene",
                payload.get("production_ease"),
                int(payload.get("production_ease_score", 8)),
                int(payload.get("competition_pivot_score", 7)),
                payload.get("scale_evidence"),
                payload.get("risks_identified"),
                payload.get("differentiation_suggestions"),
                payload.get("adjacent_subniches_4_to_6"),
                reason,
                score_total,
                json.dumps(breakdown, ensure_ascii=False),
                category,
                now,
                payload.get("discovered_keyword"),
                now,
                today,
                int(payload.get("monitoring_target_days", 5)),
                page_hash or None,
            ),
        )
        offer_id = int(cur.lastrowid)
        is_new = True
        if payload.get("discovered_keyword"):
            conn.execute(
                "UPDATE keywords SET offers_found_count = offers_found_count + 1 WHERE keyword = ?",
                (payload["discovered_keyword"],),
            )

    # Inserir Snapshot Histórico (Seção 4: preserva todo o histórico)
    conn.execute(
        """
        INSERT INTO offer_snapshots (
            offer_id, run_id, captured_at, captured_date, time_window_mode,
            active_ads_count, new_ads_published, deactivated_ads, net_ads_delta,
            video_ads_count, image_ads_count, creative_variations_note, days_running,
            price_front, price_premium, price_display, competitors_note, page_hash,
            sales_page_changes, commercial_strategy_changes, scale_or_slowdown_signal,
            score_total, category, ad_archive_ids_json
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            offer_id,
            run_id,
            now,
            today,
            win["mode"],
            active_ads,
            new_ads_pub,
            deact_ads,
            net_delta,
            int(payload.get("video_ads_count") or 0),
            int(payload.get("image_ads_count") or 0),
            payload.get("creative_variations_note") or payload.get("creatives_analysis"),
            days_running,
            price_front,
            price_premium,
            price_display,
            ", ".join(competitors) if competitors else "Sem novos concorrentes diretos",
            page_hash or None,
            page_changes,
            strat_changes,
            scale_signal,
            score_total,
            category,
            json.dumps(sorted(cur_ids), ensure_ascii=False),
        ),
    )

    if run_id:
        if is_new:
            conn.execute("UPDATE execution_runs SET new_offers_count = new_offers_count + 1 WHERE id = ?", (run_id,))
        else:
            conn.execute("UPDATE execution_runs SET offers_monitored_count = offers_monitored_count + 1 WHERE id = ?", (run_id,))

    conn.commit()
    alert_path = maybe_emit_alert(conn, offer_id, run_id)

    return {
        "offer_id": offer_id,
        "offer_key": offer_key,
        "is_new": is_new,
        "offer_name": payload.get("offer_name") or adv_name,
        "score_total": score_total,
        "category": category,
        "breakdown": breakdown,
        "alert_generated": alert_path,
    }


def cmd_upsert(args: argparse.Namespace) -> int:
    conn = get_conn()
    init_db(conn)
    if args.file:
        raw = Path(args.file).read_text(encoding="utf-8")
    else:
        raw = args.json
    parsed = json.loads(raw)
    items = parsed if isinstance(parsed, list) else [parsed]
    results = [upsert_single_offer(conn, item, args.run_id) for item in items]
    print(json.dumps(results, ensure_ascii=False, indent=2))
    return 0


def cmd_inspect_page(args: argparse.Namespace) -> int:
    info = inspect_sales_page(args.url)
    print(json.dumps(info, ensure_ascii=False, indent=2))
    return 0


def cmd_daily_report(args: argparse.Namespace) -> int:
    conn = get_conn()
    init_db(conn)
    date_ref = args.date or today_str()

    runs = conn.execute(
        "SELECT COUNT(*) AS total_runs, SUM(new_offers_count) AS new_ofs, SUM(offers_monitored_count) AS mon_ofs, SUM(alerts_triggered_count) AS alerts FROM execution_runs WHERE substr(started_at, 1, 10) = ?",
        (date_ref,),
    ).fetchone()

    top_offers = conn.execute(
        """
        SELECT * FROM offers
        WHERE category NOT IN ('Descartada')
        ORDER BY
          CASE category
            WHEN 'Recomendada para teste' THEN 1
            WHEN 'Com indícios de escala' THEN 2
            WHEN 'Promissora' THEN 3
            WHEN 'Em monitoramento' THEN 4
            WHEN 'Descoberta recente' THEN 5
            WHEN 'Saturada' THEN 6
            ELSE 7
          END ASC,
          score_total DESC
        """
    ).fetchall()

    discarded_count = conn.execute("SELECT COUNT(*) AS c FROM offers WHERE category = 'Descartada'").fetchone()["c"]
    cat_counts = conn.execute("SELECT category, COUNT(*) AS c FROM offers GROUP BY category").fetchall()

    lines = [
        f"# RELATÓRIO DIÁRIO CONSOLIDADO — OPERAÇÃO OFFER RADAR ({date_ref})",
        "",
        f"- **Gerado em:** `{iso_now()}` (Fuso `America/Sao_Paulo`)",
        f"- **Ciclos Executados Hoje:** `{runs['total_runs'] or 0}` | **Novas Ofertas Catalogadas:** `{runs['new_ofs'] or 0}` | **Monitoramentos Realizados:** `{runs['mon_ofs'] or 0}` | **Alertas Excepcionais:** `{runs['alerts'] or 0}`",
        "",
        "## 1. Distribuição do Pipeline por Categoria",
        "",
        "| Categoria Oficial | Quantidade |",
        "| :--- | :---: |",
    ]
    for c in cat_counts:
        lines.append(f"| **{c['category']}** | `{c['c']}` |")

    lines.extend(["", "## 2. Ranking das Melhores Oportunidades Ativas", ""])
    actionable = [o for o in top_offers if o["category"] != "Saturada"]
    if not actionable:
        lines.append("_Nenhuma oferta ativa qualificada acima dos filtros eliminatórios até o momento._")
    else:
        lines.append("| # | Score | Categoria | Oferta | Nicho | Preço | Ads Ativos | Dias | Checkout | Links |")
        lines.append("| :---: | :---: | :--- | :--- | :--- | :--- | :---: | :---: | :--- | :--- |")
        for idx, o in enumerate(actionable, 1):
            lp_link = f"[Página]({o['sales_page_url']})" if o["sales_page_url"] else "-"
            ad_link = f"[Ads Library]({o['ad_library_url']})"
            lines.append(
                f"| {idx} | **{o['score_total']}/100** | **{o['category']}** | {o['offer_name']} (`{o['advertiser_name']}`) | "
                f"{o['niche']} | {o['price_display']} | **{o['active_ads_count']}** | {o['days_running']}d | "
                f"`{o['checkout_platform']}` | {ad_link} / {lp_link} |"
            )

        lines.extend(["", "## 3. Dossiê Resumido das Top Oportunidades", ""])
        for o in actionable[:8]:
            lines.extend(
                [
                    f"### {o['offer_name']} — `{o['score_total']}/100` ({o['category']})",
                    f"- **Anunciante:** `{o['advertiser_name']}` | **Nicho:** {o['niche']} | **Ticket:** {o['price_display']}",
                    f"- **Métricas Observáveis:** `{o['active_ads_count']}` anúncios ativos na página | `{o['days_running']}` dias rodando | `{o['monitoring_days_count']}/{o['monitoring_target_days']}` dias monitorados no Radar",
                    f"- **Promessa & Dor:** {o['commercial_promise'] or '-'} (Dor: {o['main_pain'] or '-'})",
                    f"- **Diferenciação Recomendada (Subnichos 4º–6º / Ângulo):** {o['adjacent_subniches_4_to_6'] or o['differentiation_suggestions'] or '-'}",
                    f"- **Riscos:** {o['risks_identified'] or '-'}",
                    f"- **Links:** [Biblioteca de Anúncios]({o['ad_library_url']})" + (f" | [Página de Vendas]({o['sales_page_url']})" if o["sales_page_url"] else ""),
                    "",
                ]
            )

    saturated = [o for o in top_offers if o["category"] == "Saturada"]
    if saturated:
        lines.extend(["## 4. Ofertas Saturadas / Hiper-Escaladas (Apenas Referência para Pivotar Subnichos 4º–6º)", ""])
        for s in saturated[:10]:
            lines.append(
                f"- **{s['offer_name']}** (`{s['advertiser_name']}`) — `{s['active_ads_count']}` anúncios, `{s['days_running']}` dias: {s['discard_or_saturation_reason']} -> *Pivotagem sugerida:* {s['adjacent_subniches_4_to_6'] or '-'}"
            )

    lines.extend(
        [
            "",
            f"_Ofertas descartadas automaticamente pelos filtros do Guilherme (Expert/rosto real, WhatsApp, Quiz, E-commerce ou fora de ticket): `{discarded_count}`._",
            "",
        ]
    )

    out_path = DAILY_DIR / f"{date_ref}.md"
    out_path.write_text("\n".join(lines), encoding="utf-8")
    print(json.dumps({"daily_report_path": str(out_path), "date": date_ref, "offers_listed": len(actionable)}, ensure_ascii=False, indent=2))
    return 0


def cmd_finish_run(args: argparse.Namespace) -> int:
    conn = get_conn()
    init_db(conn)
    conn.execute(
        "UPDATE execution_runs SET status = 'completed', finished_at = ?, notes = ? WHERE id = ?",
        (iso_now(), args.notes or "Ciclo concluído com sucesso.", args.run_id),
    )
    conn.commit()
    if CHECKPOINT_PATH.exists():
        try:
            CHECKPOINT_PATH.unlink()
        except Exception:
            pass
    print(json.dumps({"run_id": args.run_id, "status": "completed", "finished_at": iso_now()}, ensure_ascii=False))
    return 0


def cmd_status(_args: argparse.Namespace) -> int:
    conn = get_conn()
    init_db(conn)
    cats = {r["category"]: r["c"] for r in conn.execute("SELECT category, COUNT(*) AS c FROM offers GROUP BY category").fetchall()}
    kw_stats = conn.execute("SELECT COUNT(*) AS total, SUM(CASE WHEN runs_count > 0 THEN 1 ELSE 0 END) AS used FROM keywords WHERE active = 1").fetchone()
    last_run = conn.execute("SELECT * FROM execution_runs ORDER BY id DESC LIMIT 1").fetchone()
    alerts = conn.execute("SELECT COUNT(*) AS c FROM alerts_log").fetchone()["c"]
    out = {
        "db_path": str(DB_PATH),
        "timestamp": iso_now(),
        "time_window": get_time_window_mode(),
        "categories": cats,
        "keywords": {"total_active": kw_stats["total"], "used_at_least_once": kw_stats["used"] or 0},
        "alerts_emitted": alerts,
        "last_run": dict(last_run) if last_run else None,
    }
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


def cmd_add_keywords(args: argparse.Namespace) -> int:
    conn = get_conn()
    init_db(conn)
    added = []
    for kw in args.keywords:
        k = kw.strip()
        if not k:
            continue
        cur = conn.execute(
            "INSERT OR IGNORE INTO keywords (keyword, niche_family, priority, created_at) VALUES (?, ?, ?, ?)",
            (k, args.family, args.priority, iso_now()),
        )
        if cur.rowcount:
            added.append(k)
    conn.commit()
    print(json.dumps({"added": added, "family": args.family}, ensure_ascii=False, indent=2))
    return 0


def cmd_generate_dossier(args: argparse.Namespace) -> int:
    conn = get_conn()
    init_db(conn)
    offer = conn.execute("SELECT * FROM offers WHERE id = ?", (args.offer_id,)).fetchone()
    if not offer:
        sys.stderr.write(f"Oferta id={args.offer_id} não encontrada.\n")
        return 1
    snapshots = conn.execute("SELECT * FROM offer_snapshots WHERE offer_id = ? ORDER BY id ASC", (args.offer_id,)).fetchall()
    md = format_alert_markdown(offer, snapshots)
    fname = f"dossie_oferta_{offer['id']:03d}_{slugify(offer['offer_name'])}_{offer['score_total']}pts.md"
    fpath = ALERTS_DIR / fname
    fpath.write_text(md, encoding="utf-8")
    print(json.dumps({"offer_id": args.offer_id, "dossier_path": str(fpath), "score": offer["score_total"], "category": offer["category"]}, ensure_ascii=False, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Motor Persistente da Operação Offer Radar 24/7")
    sub = p.add_subparsers(dest="cmd", required=True)

    s_init = sub.add_parser("init", help="Inicializa banco SQLite e diretórios")
    s_init.set_defaults(func=lambda a: (init_db(get_conn()), print('{"status":"initialized"}')) and 0)

    s_start = sub.add_parser("start-run", help="Inicia ciclo com recuperação de falhas e sorteio rotativo")
    s_start.add_argument("--run-type", default="mining_30m", choices=["mining_30m", "pilot_test", "manual", "daily_consolidation"])
    s_start.add_argument("--keywords-count", type=int, default=4)
    s_start.add_argument("--max-monitor", type=int, default=8)
    s_start.set_defaults(func=cmd_start_run)

    s_insp = sub.add_parser("inspect-page", help="Inspeciona página de vendas via HTTP seguro")
    s_insp.add_argument("--url", required=True)
    s_insp.set_defaults(func=cmd_inspect_page)

    s_up = sub.add_parser("upsert-offer", help="Cadastra ou atualiza oferta(s), gera snapshot, pontua 0-100 e dispara alertas")
    s_up.add_argument("--json", default="")
    s_up.add_argument("--file", default="")
    s_up.add_argument("--run-id", type=int, default=None)
    s_up.set_defaults(func=cmd_upsert)

    s_daily = sub.add_parser("daily-report", help="Gera relatório diário consolidado em Markdown")
    s_daily.add_argument("--date", default=None)
    s_daily.set_defaults(func=cmd_daily_report)

    s_fin = sub.add_parser("finish-run", help="Marca ciclo atual como concluído")
    s_fin.add_argument("--run-id", type=int, required=True)
    s_fin.add_argument("--notes", default="")
    s_fin.set_defaults(func=cmd_finish_run)

    s_st = sub.add_parser("status", help="Exibe status geral do banco e pipeline")
    s_st.set_defaults(func=cmd_status)

    s_kw = sub.add_parser("add-keywords", help="Adiciona novas palavras-chave descobertas à fila rotativa")
    s_kw.add_argument("keywords", nargs="+")
    s_kw.add_argument("--family", default="Descoberta Dinâmica")
    s_kw.add_argument("--priority", type=int, default=2)
    s_kw.set_defaults(func=cmd_add_keywords)

    s_dos = sub.add_parser("generate-dossier", help="Gera dossiê completo de 14 campos para uma oferta específica")
    s_dos.add_argument("--offer-id", type=int, required=True)
    s_dos.set_defaults(func=cmd_generate_dossier)

    return p


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    return int(args.func(args) or 0)


if __name__ == "__main__":
    sys.exit(main())
