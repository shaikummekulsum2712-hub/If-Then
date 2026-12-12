from datetime import datetime, timedelta, timezone
from typing import Any
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Rule, TriggerLog
from app.notifier import send_ntfy_alert
from app.schemas import TriggeredNudge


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


async def is_in_cooldown(db: AsyncSession, rule: Rule, now: datetime) -> bool:
    """Checks if this rule already triggered within its cooldown window."""
    if rule.cooldown_seconds <= 0:
        return False

    stmt = (
        select(TriggerLog.triggered_at)
        .where(TriggerLog.rule_id == rule.id)
        .order_by(desc(TriggerLog.triggered_at))
        .limit(1)
    )
    result = await db.execute(stmt)
    last_triggered = result.scalar_one_or_none()

    if last_triggered is None:
        return False

    # Ensure timezone awareness (handles SQLite in tests & Postgres in production)
    if last_triggered.tzinfo is None:
        last_triggered = last_triggered.replace(tzinfo=timezone.utc)

    return (now - last_triggered) < timedelta(seconds=rule.cooldown_seconds)


    

    return (now - last_triggered) < timedelta(seconds=rule.cooldown_seconds)


async def process_event(db: AsyncSession, metrics: dict[str, Any]) -> tuple[int, list[TriggeredNudge]]:
    """Evaluates all active rules against incoming event metrics."""
    stmt = select(Rule).where(Rule.is_active.is_(True))
    result = await db.execute(stmt)
    active_rules = result.scalars().all()

    now = datetime.now(timezone.utc)
    triggered_nudges: list[TriggeredNudge] = []

    for rule in active_rules:
        # 1. Check if the event even contains the metric this rule watches
        if rule.metric not in metrics:
            continue

        # 2. Check optional context filter (e.g., only during study mode)
        if not matches_context(metrics, rule.context_filter):
            continue

        # 3. Evaluate If X condition
        actual_value = metrics[rule.metric]
        if not evaluate_condition(actual_value, rule.operator, rule.threshold):
            continue

        # 4. Respect cooldown so we don't spam the user
        if await is_in_cooldown(db, rule, now):
            continue

        # 5. Execute Do Y action
        if rule.action_type == "ntfy_push":
            status = await send_ntfy_alert(rule.action_payload)
        else:
            status = "logged"

        # 6. Save TriggerLog in PostgreSQL
        log_entry = TriggerLog(
            rule_id=rule.id,
            event_payload=metrics,
            notification_status=status,
            triggered_at=now,
        )
        db.add(log_entry)

        triggered_nudges.append(
            TriggeredNudge(
                rule_id=rule.id,
                rule_name=rule.name,
                action_type=rule.action_type,
                action_payload=rule.action_payload,
                notification_status=status,
            )
        )

    if triggered_nudges:
        await db.commit()

    return len(active_rules), triggered_nudges
