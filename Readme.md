# If-Then

Make your own rules like "if I'm on Instagram for 10 minutes, poke me".

## How it works
1. MacroDroid on your Android phone tells the server "app opened" or "app closed".
2. The server keeps time and checks your rules every 20 seconds.
3. When a rule matches, ntfy sends a notification to your phone.

## What's where
| File | What it does |
|---|---|
| `backend/app/main.py` | the links (routes): signup, login, phone, rules |
| `backend/app/engine.py` | tracking and rule checking |
| `backend/app/auth.py` | passwords |
| `backend/app/models.py` | database tables |
| `backend/app/schemas.py` | what data is allowed in and out |
| `backend/app/notifier.py` | sends the ntfy notification |
| `backend/app/database.py` | database connection |
| `backend/app/config.py` | reads settings from `.env` |
| `frontend/` | the website |
| `tracker.py` | optional, for tracking a Windows laptop |
| `Dockerfile` | how the server is built |

## 1. Database (Supabase)
1. Open your project on supabase.com and click **Connect**.
2. Copy the **Session pooler** string.
3. Change the start from `postgresql://` to `postgresql+asyncpg://` and put your password in.
   If the password has symbols like `@` or `#`, reset it to letters and numbers only.

## 2. Run on your laptop (Windows PowerShell)
Copy `.env.example` to `backend\.env` and paste your string in it. Then, in the project folder:

    python -m venv .venv
    .venv\Scripts\activate
    pip install -r requirements-dev.txt
    cd backend
    pytest
    uvicorn app.main:app --reload

Open http://localhost:8000 and create an account. Stop it with Ctrl+C.

If activate is blocked: `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`

## 3. Put it online (Render)
1. Push this project to GitHub.
2. On render.com: **New > Web Service**, pick the repo.
3. Choose **Docker** as the language and **Free** as the plan.
4. Add an environment variable `DATABASE_URL` with the same string as your `.env`.
5. Set the health check path to `/health`, then deploy.
6. In Supabase's SQL Editor, run this once, so Supabase's public API can't read your tables:

       alter table users enable row level security;
       alter table user_rules enable row level security;
       alter table user_trigger_logs enable row level security;
       alter table phone_sessions enable row level security;
       alter table usage enable row level security;

7. On uptimerobot.com add an HTTP monitor for `https://YOUR-APP.onrender.com/health`
   every 10 minutes. Without it the free server sleeps and stops timing.

## 4. Connect your phone
Log in on your site and open **Connect your Android phone**. It shows your own links.
You need two apps: **ntfy** (gets notifications) and **MacroDroid** (reports apps).

## 5. Try it
1. In ntfy, subscribe to your topic, then press **Send me a test** on the site.
2. Make a rule: I stay on instagram for 1 minute.
3. Open Instagram and wait about 80 seconds. You should get a notification.
4. Leave Instagram. The site should stop saying you're on it.
5. Lock your phone while on Instagram. The count should stop too.

## If something breaks
| What you see | Check |
|---|---|
| App won't start, `database_url` missing | `.env` is in `backend/` and you ran the command from `backend/` |
| Database connection error | Session pooler string, `+asyncpg`, password |
| Test notification doesn't arrive | ntfy topic matches, notifications allowed for ntfy |
| Test works but rules don't | phone status says "connected", app name in the link matches the rule |
| Stops working after a while | UptimeRobot is on, MacroDroid battery is "Unrestricted" |

## Laptop tracker (optional)
    pip install -r requirements-tracker.txt
    python tracker.py --url https://YOUR-APP.onrender.com --key YOUR_TRACKER_KEY

The tracker key is on the website under **Account**.

## Docker on your laptop (optional)
Needs Docker Desktop. Don't put quotes around values in `.env`.

    docker build -t ifthen .
    docker run -p 8000:8000 --env-file backend/.env ifthen

## Not there yet
No "forgot password".
