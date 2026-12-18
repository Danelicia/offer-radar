from __future__ import annotations

import hashlib
import re
from typing import Any
from urllib.parse import parse_qs, urlparse, urlunparse

from sqlalchemy import Boolean, Column, Float, ForeignKey, Integer, String, Text, create_engine
from sqlalchemy.orm import DeclarativeBase, Session, relationship, sessionmaker

from bot.config import SEED_KEYWORDS, Settings, iso_now


class Base(DeclarativeBase):
    pass


class KeywordRow(Base):
    __tablename__ = "keywords"

    id = Column(Integer, primary_key=True, autoincrement=True)
    keyword = Column(String(160), unique=True, nullable=False, index=True)
    niche_family = Column(String(120), nullable=False)
    priority = Column(Integer, nullable=False, default=2)
    runs_count = Column(Integer, nullable=False, default=0)
    offers_found_count = Column(Integer, nullable=False, default=0)
    last_used_at = Column(String(40), nullable=True)
    active = Column(Boolean, nullable=False, default=True)
    created_at = Column(String(40), nullable=False)


class ExecutionRunRow(Base):
    __tablename__ = "execution_runs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    run_type = Column(String(40), nullable=False)
    started_at = Column(String(40), nullable=False)
    finished_at = Column(String(40), nullable=True)
    status = Column(String(40), nullable=False)
    time_window_mode = Column(String(40), nullable=False)
    recovered_from_run_id = Column(Integer, nullable=True)
    keywords_json = Column(Text, nullable=True)
    monitored_count = Column(Integer, nullable=False, default=0)
    new_offers_count = Column(Integer, nullable=False, default=0)
    discord_encontradas_sent = Column(Integer, nullable=False, default=0)
    discord_validadas_sent = Column(Integer, nullable=False, default=0)
    notes = Column(Text, nullable=True)


class OfferRow(Base):
    __tablename__ = "offers"

    id = Column(Integer, primary_key=True, autoincrement=True)
    offer_key = Column(String(64), unique=True, nullable=False, index=True)
    offer_name = Column(String(260), nullable=False)
    niche = Column(String(140), nullable=False)
    discovered_keyword = Column(String(160), nullable=True)
    niche_library_url = Column(Text, nullable=True)

    advertiser_name = Column(String(200), nullable=False)
    page_id = Column(String(64), nullable=True, index=True)
    ad_library_url = Column(Text, nullable=False)
    sales_page_url = Column(Text, nullable=True)
    normalized_sales_url = Column(Text, nullable=True, index=True)
    checkout_platform = Column(String(64), nullable=True)
    funnel_type = Column(String(40), nullable=False, default="landing_page")
    has_real_expert_face = Column(Boolean, nullable=False, default=False)
    page_like_count = Column(Integer, nullable=False, default=0)

    price_front = Column(Float, nullable=True)
    price_premium = Column(Float, nullable=True)
    price_display = Column(String(180), nullable=True)

    active_ads_count = Column(Integer, nullable=False, default=0)
    keyword_card_ads_count = Column(Integer, nullable=False, default=0)
    oldest_ad_start_date = Column(String(20), nullable=True)
    newest_ad_start_date = Column(String(20), nullable=True)
    days_running = Column(Integer, nullable=False, default=0)
    video_ads_count = Column(Integer, nullable=False, default=0)
    image_ads_count = Column(Integer, nullable=False, default=0)

    sample_headline = Column(Text, nullable=True)
    sample_copy = Column(Text, nullable=True)
    has_mockup = Column(Boolean, nullable=False, default=False)
    has_vsl = Column(Boolean, nullable=False, default=False)
    has_testimonials = Column(Boolean, nullable=False, default=False)
    has_visual_bonuses = Column(Boolean, nullable=False, default=False)
    has_two_plans = Column(Boolean, nullable=False, default=False)
    has_upgrade_popup = Column(Boolean, nullable=False, default=False)

    competitors_json = Column(Text, nullable=True)
    differentiation_4_to_6 = Column(Text, nullable=True)
    risks_note = Column(Text, nullable=True)
    discard_or_sat_reason = Column(Text, nullable=True)

    score_total = Column(Integer, nullable=False, default=0)
    score_breakdown_json = Column(Text, nullable=True)
    category = Column(String(60), nullable=False, default="Descoberta recente", index=True)

    discovered_at = Column(String(40), nullable=False)
    last_checked_at = Column(String(40), nullable=False)
    last_checked_date = Column(String(16), nullable=False)
    monitoring_days_count = Column(Integer, nullable=False, default=1)
    monitoring_target_days = Column(Integer, nullable=False, default=5)
    snapshots_count = Column(Integer, nullable=False, default=1)
    latest_page_hash = Column(String(32), nullable=True)

    sent_encontradas_at = Column(String(40), nullable=True)
    last_validadas_fp = Column(String(32), nullable=True)
    last_validadas_at = Column(String(40), nullable=True)

    snapshots = relationship("OfferSnapshotRow", back_populates="offer", cascade="all, delete-orphan")


class OfferSnapshotRow(Base):
    __tablename__ = "offer_snapshots"

    id = Column(Integer, primary_key=True, autoincrement=True)
    offer_id = Column(Integer, ForeignKey("offers.id", ondelete="CASCADE"), nullable=False, index=True)
    run_id = Column(Integer, nullable=True)
    captured_at = Column(String(40), nullable=False)
    captured_date = Column(String(16), nullable=False)
    time_window_mode = Column(String(40), nullable=False)
    active_ads_count = Column(Integer, nullable=False)
    new_ads_published = Column(Integer, nullable=False, default=0)
    deactivated_ads = Column(Integer, nullable=False, default=0)
    net_ads_delta = Column(Integer, nullable=False, default=0)
    video_ads_count = Column(Integer, nullable=False, default=0)
    image_ads_count = Column(Integer, nullable=False, default=0)
    days_running = Column(Integer, nullable=False, default=0)
    price_display = Column(String(180), nullable=True)
    page_hash = Column(String(32), nullable=True)
    page_changes_note = Column(Text, nullable=True)
    scale_signal_note = Column(Text, nullable=True)
    score_total = Column(Integer, nullable=False)
    category = Column(String(60), nullable=False)
    ad_archive_ids_json = Column(Text, nullable=True)

    offer = relationship("OfferRow", back_populates="snapshots")


def normalize_url(raw_url: str | None) -> str:
    if not raw_url:
        return ""
    u = raw_url.strip()
    if not u:
        return ""
    if not u.startswith(("http://", "https://")):
        u = "https://" + u
    p = urlparse(u)
    host = (p.hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    q = parse_qs(p.query)
    clean_q = {
        k: v
        for k, v in q.items()
        if not k.lower().startswith(("utm_", "fbclid", "gclid", "src", "sck", "ref", "_fbp"))
    }
    q_str = "&".join(f"{k}={v[0]}" for k, v in sorted(clean_q.items()) if v)
    path = p.path.rstrip("/") or ""
    return urlunparse(("https", host, path, "", q_str, ""))


def compute_offer_key(advertiser_name: str, page_id: str | None, sales_url: str | None) -> str:
    norm = normalize_url(sales_url)
    parsed = urlparse(norm) if norm else None
    dom_path = f"{parsed.hostname or ''}{parsed.path or ''}".lower() if parsed else ""
    adv = (page_id or "").strip() or re.sub(r"[^a-z0-9]+", "-", (advertiser_name or "").lower()).strip("-")
    if dom_path and not any(
        g in dom_path for g in ("facebook.com", "instagram.com", "wa.me", "whatsapp.com", "linktr.ee", "bit.ly")
    ):
        raw = f"lp::{dom_path}"
    else:
        raw = f"adv::{adv}::lp::{dom_path}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:20]


def create_session_factory(settings: Settings) -> sessionmaker[Session]:
    db_url = settings.database_url
    # Render / Heroku legacy postgres:// fix
    if db_url.startswith("postgres://"):
        db_url = "postgresql://" + db_url[len("postgres://") :]

    connect_args: dict[str, Any] = {}
    if db_url.startswith("sqlite"):
        connect_args["check_same_thread"] = False

    engine = create_engine(db_url, connect_args=connect_args, pool_pre_ping=True)
    Base.metadata.create_all(engine)

    factory = sessionmaker(bind=engine, expire_on_commit=False)
    with factory() as session:
        now = iso_now()
        existing_kws = {r[0] for r in session.query(KeywordRow.keyword).all()}
        for kw, fam, prio in SEED_KEYWORDS:
            if kw not in existing_kws:
                session.add(KeywordRow(keyword=kw, niche_family=fam, priority=prio, created_at=now))
        session.commit()
    return factory
