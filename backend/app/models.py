from datetime import datetime, timezone
from typing import Any
from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class Rule(Base):
    __tablename__ = "rules"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    # "If X" condition fields
    metric: Mapped[str] = mapped_column(String(100), nullable=False)       # e.g., "scroll_minutes"
    operator: Mapped[str] = mapped_column(String(20), nullable=False)      # e.g., "gte", "eq", "gt"
    threshold: Mapped[Any] = mapped_column(JSONB, nullable=False)          # e.g., 15 or "youtube"
    context_filter: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)  # e.g., {"session_mode": "study"}

    # Cooldown so it doesn't spam alerts
    cooldown_seconds: Mapped[int] = mapped_column(Integer, default=900, nullable=False)

    # "Do Y" action fields
    action_type: Mapped[str] = mapped_column(String(50), nullable=False)   # e.g., "ntfy_push", "db_nudge"
    action_payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False) # e.g., {"title": "Stop scrolling", "message": "Get back to work"}

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )

    # Relationship to link a rule to its trigger history
    triggers: Mapped[list["TriggerLog"]] = relationship(
        back_populates="rule", cascade="all, delete-orphan"
    )


class TriggerLog(Base):
    __tablename__ = "trigger_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    rule_id: Mapped[int] = mapped_column(ForeignKey("rules.id", ondelete="CASCADE"), nullable=False, index=True)

    # Snapshot of the incoming event that triggered the rule
    event_payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    notification_status: Mapped[str] = mapped_column(String(50), default="logged", nullable=False)

    triggered_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False, index=True
    )

    rule: Mapped["Rule"] = relationship(back_populates="triggers")
