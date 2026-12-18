#!/usr/bin/env python3
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
from contextlib import asynccontextmanager

import uvicorn
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger
from fastapi import FastAPI

from bot.config import TZ_BR, get_settings, iso_now
from bot.worker import OfferRadarWorker

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("offer_radar.main")

_cycle_lock = asyncio.Lock()


def build_app(worker: OfferRadarWorker) -> FastAPI:
    settings = worker.settings
    scheduler = AsyncIOScheduler(timezone=TZ_BR)

    async def safe_cycle(reason: str = "scheduled_30m") -> None:
        if _cycle_lock.locked():
            logger.info("Ciclo anterior ainda em execução; pulando sobreposição.")
            return
        async with _cycle_lock:
            try:
                res = await worker.run_cycle(run_type=reason)
                logger.info("Ciclo finalizado: %s", json.dumps(res, ensure_ascii=False))
            except Exception as exc:
                logger.error("Erro no ciclo agendado: %s", exc)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        scheduler.add_job(
            safe_cycle,
            IntervalTrigger(minutes=settings.mining_interval_minutes, timezone=TZ_BR),
            id="mining_30m",
            replace_existing=True,
        )
        scheduler.add_job(
            lambda: worker.send_daily_summary(),
            CronTrigger(hour=settings.daily_report_hour, minute=0, timezone=TZ_BR),
            id="daily_digest",
            replace_existing=True,
        )
        scheduler.start()
        logger.info(
            "Offer Radar 24/7 iniciado! Ciclo a cada %d min + Consolidado às %02d:00 (America/Sao_Paulo).",
            settings.mining_interval_minutes,
            settings.daily_report_hour,
        )
        # Dispara primeiro ciclo em background logo após subir o servidor
        asyncio.create_task(safe_cycle("startup_boot"))
        yield
        scheduler.shutdown(wait=False)

    app = FastAPI(title="Offer Radar 24/7 Headless Worker", lifespan=lifespan)

    @app.get("/")
    @app.get("/health")
    def health():
        return {"ok": True, "service": "offer-radar-24-7", "ts": iso_now()}

    @app.get("/status")
    def status():
        return worker.get_status()

    @app.post("/trigger")
    async def trigger_now():
        if _cycle_lock.locked():
            return {"triggered": False, "reason": "cycle_already_running"}
        asyncio.create_task(safe_cycle("manual_http_trigger"))
        return {"triggered": True, "ts": iso_now()}

    return app


async def _run_cli() -> int:
    parser = argparse.ArgumentParser(description="Offer Radar 24/7 — Mineração Autônoma Low Ticket + Discord")
    parser.add_argument("--once", action="store_true", help="Executa 1 ciclo completo de mineração/monitoramento e encerra")
    parser.add_argument("--daily", action="store_true", help="Envia o consolidado diário no Discord e encerra")
    parser.add_argument("--flush-discord", action="store_true", help="Envia ofertas pendentes já salvas no banco para o Discord")
    parser.add_argument("--test-discord", action="store_true", help="Envia mensagem de teste nos canais #ofertas-encontradas e #ofertas-validadas")
    parser.add_argument("--status", action="store_true", help="Mostra status JSON do banco e encerra")
    parser.add_argument("--keywords", type=int, default=None, help="Sobrescreve quantidade de palavras-chave neste ciclo")
    args = parser.parse_args()

    settings = get_settings()
    if args.keywords is not None:
        settings.keywords_per_cycle = args.keywords
    worker = OfferRadarWorker(settings)

    if args.status:
        print(json.dumps(worker.get_status(), ensure_ascii=False, indent=2))
        return 0

    if args.test_discord:
        enc_ok = worker.discord._post_payload(
            "encontradas",
            {
                "username": "Offer Radar 24/7",
                "embeds": [
                    {
                        "title": "✅ Offer Radar 24/7 Conectado — #ofertas-encontradas",
                        "description": "Canal pronto para receber novas ofertas low ticket filtradas na Biblioteca da Meta!",
                        "color": 0x3498DB,
                    }
                ],
            },
        )
        val_ok = worker.discord._post_payload(
            "validadas",
            {
                "username": "Offer Radar 24/7",
                "embeds": [
                    {
                        "title": "🏆 Offer Radar 24/7 Conectado — #ofertas-validadas",
                        "description": "Canal pronto para receber ofertas validadas/escaladas (Método Guilherme Ferreira) e o consolidado diário!",
                        "color": 0x2ECC71,
                    }
                ],
            },
        )
        print(json.dumps({"encontradas_ok": enc_ok, "validadas_ok": val_ok}, indent=2))
        return 0

    if args.flush_discord:
        res = worker.flush_pending_discord()
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    if args.daily:
        ok = worker.send_daily_summary()
        print(json.dumps({"daily_sent": ok}, indent=2))
        return 0

    if args.once:
        res = await worker.run_cycle(run_type="cli_once")
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    # Modo padrão 24/7 (Daemon + Healthcheck HTTP p/ Hosts Gratuitos)
    app = build_app(worker)
    config = uvicorn.Config(app, host="0.0.0.0", port=settings.port, log_level="info")
    server = uvicorn.Server(config)
    await server.serve()
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(_run_cli()))
