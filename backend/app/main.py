import asyncio
import logging
import secrets
from contextlib import asynccontextmanager, suppress
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Query, status
from fastapi.staticfiles import StaticFiles
from sqlalchemy import desc, func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import check_password, hash_password, remember_failure, too_many_tries
from app.config import settings
from app.database import AsyncSessionLocal, Base, engine, get_db
from app.engine import aware, local_day, lock, phone_event, process_event, tick
from app.models import PhoneSession, Rule, TriggerLog, Usage, User
from app.notifier import send_ntfy_alert
from app.schemas import (
    EventEvaluationResponse,
    EventIn,
    FocusIn,
    LoginIn,
    RuleCreate,
    RuleResponse,
    SignupIn,
    TriggerLogResponse,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(name)s | %(message)s")
logger = logging.getLogger(__name__)

TICK_SECONDS = 20
MAX_RULES = 30


async def timer_loop():
    while True:
        await asyncio.sleep(TICK_SECONDS)
        try:
            async with AsyncSessionLocal() as db:
                await tick(db)
        except Exception:
            logger.exception("Timer tick failed")  # keep looping


@asynccontextmanager
async def lifespan(app: FastAPI):
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    timer = asyncio.create_task(timer_loop())
    logger.info("RuleCoach started.")
    yield
    timer.cancel()
    with suppress(asyncio.CancelledError):
        await timer
    await engine.dispose()


app = FastAPI(title=settings.app_name, lifespan=lifespan)


async def current_user(x_key: str = Header(...), db: AsyncSession = Depends(get_db)) -> User:
    user = await db.get(User, x_key)
    if not user:
        raise HTTPException(status_code=401, detail="Unknown key")
    return user


@app.get("/health")
async def health_check(db: AsyncSession = Depends(get_db)):
    await db.execute(text("SELECT 1"))
    return {"status": "ok", "service": settings.app_name}


@app.post("/signup", status_code=status.HTTP_201_CREATED)
async def signup(body: SignupIn, db: AsyncSession = Depends(get_db)):
    user = User(
        key=secrets.token_urlsafe(32),
        username=body.username.lower(),
        password_hash=hash_password(body.password),
        phone_key=secrets.token_urlsafe(16),
        topic=f"ifthen-{secrets.token_hex(8)}",
        tz_offset=body.tz_offset,
    )
    db.add(user)
    try:
        await db.commit()
    except IntegrityError:
        raise HTTPException(status_code=409, detail="That username is taken")
    return {"key": user.key}


@app.post("/login")
async def login(body: LoginIn, db: AsyncSession = Depends(get_db)):
    username = body.username.lower()
    if too_many_tries(username):
        raise HTTPException(status_code=429, detail="Too many tries. Wait 5 minutes.")
    user = await db.scalar(select(User).where(User.username == username))
    if not user or not check_password(body.password, user.password_hash):
        remember_failure(username)
        raise HTTPException(status_code=401, detail="Wrong username or password")
    return {"key": user.key}


@app.get("/me")
async def me(user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    now = datetime.now(timezone.utc)
    day = local_day(user, now)

    rows = (await db.execute(select(Usage).where(Usage.user_key == user.key, Usage.day == day))).scalars()
    today = {row.app: row.seconds for row in rows}
    session = await db.get(PhoneSession, user.key)
    if session:  # include what's open right now
        today[session.app] = today.get(session.app, 0) + int((now - aware(session.opened_at)).total_seconds())

    times = (await db.execute(
        select(TriggerLog.triggered_at).join(Rule)
        .where(Rule.user_key == user.key).order_by(desc(TriggerLog.triggered_at)).limit(200)
    )).scalars()

    return {
        "username": user.username,
        "phone_key": user.phone_key,
        "topic": user.topic,
        "focus_seconds": int((now - aware(user.focus_since)).total_seconds()) if user.focus_since else None,
        "phone_connected": user.phone_seen_at is not None,
        "open_app": session.app if session else None,
        "today": {name: round(seconds / 60, 1) for name, seconds in today.items()},
        "nudges_today": sum(local_day(user, aware(t)) == day for t in times),
    }


@app.post("/focus")
async def set_focus(body: FocusIn, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    user.focus_since = datetime.now(timezone.utc) if body.on else None
    await db.commit()
    return {"on": body.on}


# MacroDroid calls this. GET so the phone setup is just "paste a link".
@app.api_route("/phone/{phone_key}", methods=["GET", "POST"])
async def phone(
    phone_key: str,
    state: Literal["open", "close"],
    app_name: str = Query("", alias="app", max_length=50),
    db: AsyncSession = Depends(get_db),
):
    user = await db.scalar(select(User).where(User.phone_key == phone_key))
    if not user:
        raise HTTPException(status_code=401, detail="Unknown key")
    name = app_name.lower().strip()
    name = "x" if name == "twitter" else name
    if state == "open" and not name:
        raise HTTPException(status_code=422, detail="Add &app=instagram (or any app name) to the link")
    await phone_event(db, user, name, state)
    return {"ok": True}


@app.post("/test-push")
async def test_push(user: User = Depends(current_user)):
    result = await send_ntfy_alert(user.topic, "It works 🎉", "This is how your nudges will show up.")
    return {"status": result}


@app.post("/rules", response_model=RuleResponse, status_code=status.HTTP_201_CREATED)
async def create_rule(rule_in: RuleCreate, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    count = await db.scalar(select(func.count()).select_from(Rule).where(Rule.user_key == user.key))
    if count >= MAX_RULES:
        raise HTTPException(status_code=400, detail=f"You can have up to {MAX_RULES} rules")
    rule = Rule(**rule_in.model_dump(), user_key=user.key)
    db.add(rule)
    await db.commit()
    await db.refresh(rule)
    return rule


@app.get("/rules", response_model=list[RuleResponse])
async def list_rules(user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Rule).where(Rule.user_key == user.key).order_by(Rule.id))
    return result.scalars().all()


@app.delete("/rules/{rule_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_rule(rule_id: int, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    rule = await db.get(Rule, rule_id)
    if not rule or rule.user_key != user.key:
        raise HTTPException(status_code=404, detail="Rule not found")
    await db.delete(rule)
    await db.commit()


# The website (tab leaving) and tracker.py (laptop) report here
@app.post("/events", response_model=EventEvaluationResponse)
async def ingest_event(event: EventIn, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    async with lock:
        count, nudges = await process_event(db, user, event.metrics)
    return EventEvaluationResponse(evaluated_rules=count, triggered_count=len(nudges), nudges=nudges)


@app.get("/nudges", response_model=list[TriggerLogResponse])
async def list_nudges(
    limit: int = Query(20, ge=1, le=100),
    user: User = Depends(current_user),
    db: AsyncSession = Depends(get_db),
):
    stmt = (
        select(TriggerLog, Rule).join(Rule)
        .where(Rule.user_key == user.key)
        .order_by(desc(TriggerLog.triggered_at), desc(TriggerLog.id))
        .limit(limit)
    )
    return [
        TriggerLogResponse(
            id=log.id,
            rule_id=rule.id,
            rule_name=rule.name,
            message=str(rule.action_payload.get("message", "")),
            event_payload=log.event_payload,
            notification_status=log.notification_status,
            triggered_at=aware(log.triggered_at),
        )
        for log, rule in (await db.execute(stmt)).all()
    ]


# Serve the website from the same server (keep this last, so the routes above win)
app.mount("/", StaticFiles(directory=Path(__file__).resolve().parents[2] / "frontend", html=True), name="frontend")
