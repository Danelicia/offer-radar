from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote_plus
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

TZ_BR = ZoneInfo(os.getenv("TZ", "America/Sao_Paulo"))


@dataclass
class Settings:
    database_url: str = (
        os.getenv("DATABASE_URL", "").strip()
        or f"sqlite:///{(BASE_DIR / 'data' / 'offer_radar_bot.db').as_posix()}"
    )
    discord_webhook_encontradas: str = os.getenv("DISCORD_WEBHOOK_ENCONTRADAS", "").strip()
    discord_webhook_validadas: str = os.getenv("DISCORD_WEBHOOK_VALIDADAS", "").strip()
    discord_bot_token: str = os.getenv("DISCORD_BOT_TOKEN", "").strip()
    discord_channel_encontradas_id: str = os.getenv("DISCORD_CHANNEL_ENCONTRADAS_ID", "").strip()
    discord_channel_validadas_id: str = os.getenv("DISCORD_CHANNEL_VALIDADAS_ID", "").strip()

    mining_interval_minutes: int = int(os.getenv("MINING_INTERVAL_MINUTES", "30"))
    keywords_per_cycle: int = int(os.getenv("KEYWORDS_PER_CYCLE", "3"))
    max_candidates_per_keyword: int = int(os.getenv("MAX_CANDIDATES_PER_KEYWORD", "4"))
    max_monitors_per_cycle: int = int(os.getenv("MAX_MONITORS_PER_CYCLE", "6"))
    daily_report_hour: int = int(os.getenv("DAILY_REPORT_HOUR", "20"))
    min_ads_for_encontradas: int = int(os.getenv("MIN_ADS_FOR_ENCONTRADAS", "3"))
    min_days_for_validadas: int = int(os.getenv("MIN_DAYS_FOR_VALIDADAS", "3"))
    min_score_for_discord: int = int(os.getenv("MIN_SCORE_FOR_DISCORD", "75"))
    min_score_for_validadas: int = int(os.getenv("MIN_SCORE_FOR_VALIDADAS", "90"))
    max_monitoring_days: int = int(os.getenv("MAX_MONITORING_DAYS", "5"))
    port: int = int(os.getenv("PORT", "7860"))
    headless: bool = os.getenv("HEADLESS", "true").lower() != "false"


def get_settings() -> Settings:
    (BASE_DIR / "data").mkdir(parents=True, exist_ok=True)
    return Settings()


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
            "label": "Janela Ouro (12h–17h)",
            "is_night_pause_window": False,
        }
    if h >= 22 or h < 5:
        return {
            "mode": "NIGHT_CAUTION",
            "label": "Madrugada (22h–05h — proteção contra falso corte)",
            "is_night_pause_window": True,
        }
    return {
        "mode": "STANDARD_WINDOW",
        "label": "Diurno Padrão",
        "is_night_pause_window": False,
    }


def ad_library_keyword_url(keyword: str) -> str:
    q = quote_plus(keyword)
    return (
        "https://www.facebook.com/ads/library/"
        f"?active_status=active&ad_type=all&country=BR&is_targeted_country=false&media_type=all&q={q}&search_type=keyword_unordered"
    )


def ad_library_page_url(page_id: str, advertiser_name: str = "") -> str:
    if page_id and str(page_id).strip().isdigit():
        return (
            "https://www.facebook.com/ads/library/"
            f"?active_status=active&ad_type=all&country=BR&is_targeted_country=false&media_type=all&search_type=page&view_all_page_id={str(page_id).strip()}"
        )
    return ad_library_keyword_url(advertiser_name)


# 62+ palavras-chave rotativas: núcleo Guilherme Ferreira + "renda extra apenas 10" + expansão multi-nicho
SEED_KEYWORDS: list[tuple[str, str, int]] = [
    ("dinâmicas apenas 10", "Dinâmicas & Atividades (Core Guilherme)", 1),
    ("renda extra apenas 10", "Renda Extra (Core Guilherme)", 1),
    ("PDF apenas 10", "Formato + Preço (Core Guilherme)", 1),
    ("curso apenas 27", "Curso Low Ticket (Core Guilherme)", 1),
    ("curso apenas 37", "Curso Low Ticket (Core Guilherme)", 1),
    ("artesanato apenas 10", "Artesanato & DIY (Core Guilherme)", 1),
    ("atividades prontas apenas 10", "Dinâmicas & Atividades (Core Guilherme)", 1),
    ("renda extra apenas 15", "Renda Extra (Core Guilherme)", 1),
    ("renda extra apenas 17", "Renda Extra (Core Guilherme)", 1),
    ("renda extra apenas 19", "Renda Extra (Core Guilherme)", 1),
    ("renda extra apenas 27", "Renda Extra (Core Guilherme)", 1),
    ("PDF apenas 15", "Formato + Preço (Core Guilherme)", 1),
    ("PDF apenas 17", "Formato + Preço (Core Guilherme)", 1),
    ("PDF apenas 19", "Formato + Preço (Core Guilherme)", 1),
    ("dinâmicas prontas", "Dinâmicas & Atividades (Core Guilherme)", 1),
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
    ("apostila apenas 10", "Formato + Preço Expandido", 2),
    ("pack apenas 10", "Formato + Preço Expandido", 2),
    ("kit apenas 10", "Formato + Preço Expandido", 2),
    ("guia apenas 10", "Formato + Preço Expandido", 2),
    ("planilha apenas 10", "Produtividade & Finanças", 2),
    ("acesso vitalício R$ 10", "Formato + Preço Expandido", 2),
    ("acesso imediato R$ 9,90", "Formato + Preço Expandido", 2),
    ("bônus exclusivos R$ 10", "Formato + Preço Expandido", 2),
    ("slides prontos aulas", "Educação & Professores", 2),
    ("crochê receitas PDF", "Artesanato & DIY", 3),
    ("amigurumi receitas apenas", "Artesanato & DIY", 3),
    ("moldes prontos PDF", "Artesanato & DIY", 3),
    ("sabonete artesanal receitas", "Artesanato & Renda Extra", 3),
    ("velas aromáticas apostila", "Artesanato & Renda Extra", 3),
    ("confeitaria receitas apenas 10", "Gastronomia & Renda Extra", 3),
    ("conservas receitas PDF", "Gastronomia & Renda Extra", 3),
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
    ("corte laser vetores MDF", "Maker & Renda Extra", 3),
    ("cifras simplificadas PDF", "Música & Instrumentos", 3),
    ("violão iniciante apostila", "Música & Instrumentos", 3),
    ("treino em casa ficha PDF", "Fitness & Bem-Estar", 3),
    ("jogos pedagógicos imprimir", "Educação & Família", 3),
]
