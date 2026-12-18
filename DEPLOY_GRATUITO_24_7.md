# Guia Rápido — Colocar o Offer Radar 24/7 no Ar de Graça + Discord (Recanto Seletto)

O software não precisa de tela nem intervenção manual: ele roda 100% em background, pesquisa na Biblioteca da Meta, audita o volume real da página do anunciante, analisa a página de vendas, acompanha por **3 a 5 dias** e manda tudo formatado nos dois canais do servidor **Recanto Seletto**:
- **`#ofertas-encontradas`** → Toda nova oferta *faceless* de página de vendas low ticket aprovada na triagem (com link da oferta na Meta, link do site de vendas e link da busca do nicho).
- **`#ofertas-validadas`** → Apenas ofertas que batem os critérios de validação/escala do Guilherme Ferreira (`Com indícios de escala` / `Recomendada para teste`) + o consolidado diário às 20h.

---

## Passo 1 — Pegar os 2 Webhooks do Discord (30 segundos)

1. No servidor **Recanto Seletto**, clique na **engrenagem (`Editar canal`)** ao lado de **`#ofertas-encontradas`**.
2. Vá em **Integrações** → **Webhooks** → **Novo Webhook** → **Copiar URL do Webhook**.
   - Esse será o seu `DISCORD_WEBHOOK_ENCONTRADAS`.
3. Repita na **engrenagem (`Editar canal`)** ao lado de **`#ofertas-validadas`** → **Integrações** → **Webhooks** → **Novo Webhook** → **Copiar URL do Webhook**.
   - Esse será o seu `DISCORD_WEBHOOK_VALIDADAS`.

---

## Passo 2 — Banco de Dados Grátis na Nuvem (Para Nunca Perder o Histórico de 3–5 Dias)

Em qualquer host gratuito em nuvem, o disco local do container reseta quando reinicia. Para o histórico de monitoramento durar para sempre de graça:
1. Crie uma conta gratuita (sem cartão) no **Neon.tech** (`https://neon.tech`) ou **Supabase** (`https://supabase.com`).
2. Crie um projeto gratuito e copie a **Connection String PostgreSQL** (`postgresql://...`).
   - Essa será a sua `DATABASE_URL`.

---

## Passo 3 — Escolher Onde Rodar 24/7 de Graça

### Opção A (Recomendada — Melhor Host Grátis p/ Playwright): Hugging Face Spaces (Docker • 16 GB RAM Grátis!)
Enquanto Render/Koyeb grátis têm apenas 512 MB de RAM, o **Hugging Face Spaces Free CPU** entrega **2 vCPUs e 16 GB de RAM de graça**, rodando o Chromium do Playwright com folga total:
1. Crie uma conta grátis em `https://huggingface.co` → clique em **New Space**.
2. Escolha:
   - **Space SDK:** `Docker` (Blank)
   - **Hardware:** `CPU basic · 2 vCPU · 16 GB · FREE`
   - **Visibility:** `Public` (seus webhooks ficam invisíveis nos *Secrets* criptografados!).
3. Em **Settings → Variables and secrets → New secret**, adicione:
   - `DISCORD_WEBHOOK_ENCONTRADAS` = *(URL do webhook de `#ofertas-encontradas`)*
   - `DISCORD_WEBHOOK_VALIDADAS` = *(URL do webhook de `#ofertas-validadas`)*
   - `DATABASE_URL` = *(URL Postgres do Neon/Supabase)*
4. Envie os arquivos desta pasta (`Dockerfile`, `requirements.txt`, `main.py`, `MANUAL_OPERACIONAL.md` e pasta `bot/`) para o repositório do Space.
5.*(Dica para não hibernar após 48h sem visita)*: cadastre a URL pública `/health` do seu Space no **UptimeRobot** (`https://uptimerobot.com`, grátis) com ping a cada 15 minutos — ele ficará online **24/7 ininterruptamente**.

### Opção B (Zero Servidor — Roda a Cada 30 Min na Nuvem do GitHub): GitHub Actions
Já deixei o arquivo `.github/workflows/offer_radar_cron.yml` pronto:
1. Suba esta pasta para um repositório no GitHub.
2. Vá em **Settings → Secrets and variables → Actions → New repository secret** e cadastre:
   - `DISCORD_WEBHOOK_ENCONTRADAS`
   - `DISCORD_WEBHOOK_VALIDADAS`
   - `DATABASE_URL` *(opcional — se deixar vazio, o próprio workflow salva o arquivo SQLite automaticamente no repositório a cada ciclo!)*.
3. Na aba **Actions**, ative o workflow **Offer Radar 24/7 Mining** e clique em **Run workflow** para disparar o primeiro teste imediato!

### Opção C — Rodar Localmente / Qualquer VPS (Oracle Free Tier, Render, Koyeb, Railway)
```powershell
copy .env.example .env
# Cole os 2 webhooks no arquivo .env e teste a conexão com o Discord:
python main.py --test-discord

# Rodar 1 ciclo imediato:
python main.py --once

# Ou deixar rodando 24/7 continuamente:
python main.py
```
