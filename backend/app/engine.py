import asyncio
from datetime import datetime, timedelta, timezone
from typing import Any
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import PhoneSession, Rule, TriggerLog, Usage, User
from app.notifier import send_ntfy_alert
from app.schemas import TriggeredNudge

# The timer and incoming requests take turns, so one rule can't fire twice at once
lock = asyncio.Lock()

# If the phone never says "closed" (died, no internet), forget the session after this
MAX_SESSION = timedelta(hours=3)


def evaluate_condition(actual: Any, operator: str, threshold: Any) -> bool:
    """Deterministic, safe comparison without eval()."""
    try:
        if operator == "eq":
            return actual == threshold
        if operator == "neq":
            return actual != threshold
        if operator == "gt":
            return actual > threshold
        if operator == "gte":
            return actual >= threshold
        if operator == "lt":
            return actual < threshold
        if operator == "lte":
            return actual <= threshold
        if operator == "in":
            return actual in threshold
    except TypeError:
        # e.g., user sent a string "hello" for a rule expecting a number >= 15
        return False
    return False


def matches_context(metrics: dict[str, Any], context_filter: dict[str, Any] | None) -> bool:
    """Checks if optional context (e.g. {'session_mode': 'study'}) matches incoming event."""
    if not context_filter:
        return True
    return all(metrics.get(key) == val for key, val in context_filter.items())


def aware(moment: datetime) -> datetime:
    """SQLite (tests) drops the timezone, Postgres keeps it."""
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def local_day(user: User, now: datetime) -> str:
    return (now - timedelta(minutes=user.tz_offset)).date().isoformat()


def session_mode(user: User) -> str:
    return "study" if user.focus_since else "free"


async def is_in_cooldown(db: AsyncSession, rule: Rule, now: datetime) -> bool:
    """Checks if this rule already triggered within its cooldown window."""
    stmt = (
        select(TriggerLog.triggered_at)
        .where(TriggerLog.rule_id == rule.id)
        .order_by(desc(TriggerLog.triggered_at))
        .limit(1)
    )
    last_triggered = (await db.execute(stmt)).scalar_one_or_none()
    if last_triggered is None:
        return False
    return (now - aware(last_triggered)) < timedelta(seconds=rule.cooldown_seconds)


async def process_event(db: AsyncSession, user: User, metrics: dict[str, Any]) -> tuple[int, list[TriggeredNudge]]:
    """Checks this person's rules against what is happening right now."""
    stmt = select(Rule).where(Rule.user_key == user.key, Rule.is_active.is_(True))
    active_rules = (await db.execute(stmt)).scalars().all()

    now = datetime.now(timezone.utc)
    # The Focus button on the website decides the mode, not the sender
    metrics = {**metrics, "session_mode": session_mode(user)}
    triggered_nudges: list[TriggeredNudge] = []

    for rule in active_rules:
        if rule.metric not in metrics:
            continue
        if not matches_context(metrics, rule.context_filter):
            continue
        if not evaluate_condition(metrics[rule.metric], rule.operator, rule.threshold):
            continue
        if await is_in_cooldown(db, rule, now):
            continue

        if rule.action_type == "ntfy_push":
            status = await send_ntfy_alert(
                user.topic,
                str(rule.action_payload.get("title") or rule.name),
                str(rule.action_payload.get("message") or "One of your rules went off."),
            )
        else:
            status = "logged"

        db.add(TriggerLog(rule_id=rule.id, event_payload=metrics, notification_status=status, triggered_at=now))
        triggered_nudges.append(
            TriggeredNudge(
                rule_id=rule.id,
                rule_name=rule.name,
                action_type=rule.action_type,
                action_payload=rule.action_payload,
                notification_status=status,
            )
        )

    await db.commit()
    return len(active_rules), triggered_nudges


# ---------- Phone tracking ----------

async def seconds_today(db: AsyncSession, user: User, app: str, now: datetime) -> int:
    row = await db.get(Usage, (user.key, local_day(user, now), app))
    return row.seconds if row else 0


async def save_time(db: AsyncSession, user: User, session: PhoneSession, now: datetime) -> None:
    """Adds a finished session to today's total."""
    duration = now - aware(session.opened_at)
    if duration > MAX_SESSION:  # we clearly missed the "closed" message, so don't count it
        return
    day = local_day(user, now)
    row = await db.get(Usage, (user.key, day, session.app))
    if not row:
        row = Usage(user_key=user.key, day=day, app=session.app, seconds=0)
        db.add(row)
    row.seconds += int(duration.total_seconds())


async def check_session(db: AsyncSession, user: User, session: PhoneSession) -> None:
    """Works out how long the app has been open and runs the rules."""
    now = datetime.now(timezone.utc)
    current = (now - aware(session.opened_at)).total_seconds()
    before = await seconds_today(db, user, session.app, now)
    await process_event(db, user, {
        "active_app": session.app,
        "app_minutes": round(current / 60, 2),
        "today_minutes": round((before + current) / 60, 2),
    })


async def phone_event(db: AsyncSession, user: User, app: str, state: str) -> None:
    """The phone says an app was opened or closed."""
    async with lock:
        now = datetime.now(timezone.utc)
        user.phone_seen_at = now
        session = await db.get(PhoneSession, user.key)

        if state == "open":
            if session and session.app == app:
                await db.commit()  # same app reported twice: keep the original start time
                return
            if session:
                await save_time(db, user, session, now)
                session.app, session.opened_at = app, now
            else:
                session = PhoneSession(user_key=user.key, app=app, opened_at=now)
                db.add(session)
            await db.commit()
            await check_session(db, user, session)  # for "the moment I open it" rules
        else:
            # Switching Instagram -> YouTube can deliver "closed" just after "opened",
            # so ignore a close that arrives within 3 seconds of an open
            if session and now - aware(session.opened_at) > timedelta(seconds=3):
                await save_time(db, user, session, now)
                await db.delete(session)
            await db.commit()


async def tick(db: AsyncSession) -> None:
    """Runs every few seconds: is anyone still sitting in an app?"""
    async with lock:
        for session in (await db.execute(select(PhoneSession))).scalars().all():
            if datetime.now(timezone.utc) - aware(session.opened_at) > MAX_SESSION:
                await db.delete(session)
                await db.commit()
                continue
            user = await db.get(User, session.user_key)
            await check_session(db, user, session)
