# LifeOS AI – Your Personal Daily-Life Assistant

LifeOS AI is a modular, AI-powered personal assistant built for **Telegram** using **Python FastAPI**, **aiogram v3**, **Neon PostgreSQL**, **SQLAlchemy 2.0**, **Alembic**, **OpenAI tool calling**, and a **persistent background scheduler**.

---

## Core Modules
1. **Personal AI Assistant** — Natural-language English & Hindi conversation, long-term memory (`/remember`, `/memories`), personal task management (`/tasks`), daily summary (`/today`), and privacy controls (`/export_data`, `/delete_data`).
2. **Study Assistant** — Subject & chapter tracking, dynamic revision timetables from unfinished chapters, study notes, upcoming exams, and AI concept explanations/MCQs/viva (`/study`).
3. **Developer Assistant** — Project registry, dev tasks, error log notes, async HTTP uptime monitoring with downtime/recovery alerts, and read-only GitHub repo inspection (`/dev`).
4. **Money Manager** — Atomic `NUMERIC(12, 2)` ledger for expenses, income, budgets with threshold warnings, lent/borrowed tracking, monthly reports, and PNG spending charts (`/expense`, `/income`, `/balance`, `/monthly_report`).
5. **Reminder & Calendar** — Timezone-aware (`Asia/Kolkata` default) one-time & recurring reminders, follow-up check-in buttons, calendar events, and automated morning briefings, evening check-ins, and Sunday weekly reports (`/remind`, `/calendar`).

---

## Local Setup

1. **Create & activate virtual environment**
   ```bash
   cd lifeos-ai
   python -m venv .venv
   # Windows PowerShell:
   .\.venv\Scripts\Activate.ps1
   # Linux/macOS:
   source .venv/bin/activate
   pip install -r requirements.txt
   ```

2. **Configure environment variables**
   ```bash
   cp .env.example .env
   ```
   Fill in:
   - `BOT_TOKEN` from [@BotFather](https://t.me/BotFather)
   - `TELEGRAM_ADMIN_ID` (your numeric Telegram user ID from `@userinfobot`)
   - `OPENAI_API_KEY` from [OpenAI](https://platform.openai.com/api-keys)
   - `DATABASE_URL` (SQLite for quick local dev, or your [Neon](https://neon.tech) PostgreSQL connection string)

3. **Run database migrations**
   ```bash
   alembic upgrade head
   ```

4. **Start locally (Polling + Scheduler)**
   ```bash
   python -m scripts.run_polling
   ```

5. **Run automated tests**
   ```bash
   pytest -v
   ```

---

## Production Deployment (Neon + Render)

1. **Neon PostgreSQL:** Create a project on Neon and copy the connection string into `DATABASE_URL` (e.g. `postgresql://user:pass@ep-xxx.neon.tech/neondb?sslmode=require`). Enable Neon automated backups/PITR in the Neon console.
2. **Render Blueprint:** Push this repo to GitHub and connect it to Render using `render.yaml`, which provisions:
   - `lifeos-ai-api` (FastAPI web service receiving `/webhook/telegram` with `X-Telegram-Bot-Api-Secret-Token` validation)
   - `lifeos-ai-worker` (`python -m app.worker` running persistent reminders, automations, and website uptime checks)
3. **Set Telegram Webhook (automatic on web startup in `BOT_MODE=webhook`, or run manually):**
   ```bash
   python -m scripts.set_webhook
   ```

---

## Security Architecture
- **Telegram Allowlist:** Only `TELEGRAM_ADMIN_ID` can interact with the bot.
- **Webhook Verification:** Constant-time comparison against `WEBHOOK_SECRET`.
- **Safe AI Tool Execution:** LLM cannot run raw SQL or shell commands; all actions pass through `app/security/permissions.py` and are audited in `agent_actions`.
- **Explicit Confirmations:** Financial edits/deletions and destructive actions require tapping **Approve** on an inline Telegram confirmation button.
