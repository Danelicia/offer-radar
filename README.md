---
title: Offer Radar 24 7
emoji: 📡
colorFrom: blue
colorTo: green
sdk: docker
app_port: 7860
pinned: false
---

# Operação Offer Radar 24/7 — Inteligência de Ofertas Low Ticket (Brasil)

Worker autônomo *headless* (sem interface visual) para mineração contínua a cada 30 minutos na Biblioteca de Anúncios da Meta, monitoramento individual de **3 a 5 dias consecutivos**, pontuação de `0 a 100` baseada na metodologia **Guilherme Ferreira** e envio automático via Discord (`#ofertas-encontradas` e `#ofertas-validadas`).

## Rotas de Saúde (Healthcheck / UptimeRobot)

- `GET /health` — Retorna `{"ok": true}` (use esta URL no UptimeRobot a cada 15 min para manter o Space acordado 24/7).
- `GET /status` — Retorna estatísticas em JSON dos ciclos executados, palavras-chave rotacionadas e contagem por categoria.

## Secrets Necessários no Hugging Face Spaces (`Settings -> Variables and secrets -> New secret`)

- `DISCORD_WEBHOOK_ENCONTRADAS`: Webhook do canal `#ofertas-encontradas`
- `DISCORD_WEBHOOK_VALIDADAS`: Webhook do canal `#ofertas-validadas`
- `DATABASE_URL`: String PostgreSQL gratuita (Neon.tech ou Supabase) para persistir o histórico dos 3 a 5 dias de monitoramento
