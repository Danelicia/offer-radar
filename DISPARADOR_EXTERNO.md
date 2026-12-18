# Disparador externo (reserva do agendamento do GitHub)

O workflow já tem `cron: */30 * * * *`. Em 18/12/2026 o primeiro disparo automático (evento `schedule`) apareceu na execução #17.
Use este disparador só se, na aba Actions, as execuções do tipo `schedule` ficarem raras ou pararem.

A fila do workflow (`concurrency: offer-radar`) evita execuções simultâneas, então os dois disparos podem coexistir.

## 1. Token do GitHub (você cria; não cole no chat)
GitHub → Settings → Developer settings → Personal access tokens → **Fine-grained tokens** → Generate:
- Repository access: **Only select repositories** → `Danelicia/offer-radar`
- Permissions → Repository → **Actions: Read and write** (nada além disso)
- Expiração: 90 dias (anote para renovar)

## 2. Serviço de agendamento (ex.: cron-job.org, conta gratuita)
Crie um job com:
- URL: `https://api.github.com/repos/Danelicia/offer-radar/actions/workflows/offer_radar_cron.yml/dispatches`
- Método: `POST`
- Agenda: a cada 30 minutos
- Cabeçalhos:
  - `Authorization: Bearer <SEU_TOKEN>`
  - `Accept: application/vnd.github+json`
  - `X-GitHub-Api-Version: 2022-11-28`
  - `Content-Type: application/json`
- Corpo: `{"ref":"main"}`
- Resposta esperada: **204**

## 3. Conferir
Aba Actions → execuções com evento `workflow_dispatch` aparecendo a cada 30 min.
