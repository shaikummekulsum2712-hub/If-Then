from datetime import datetime, timezone
from typing import Any
from sqlalchemy import DateTime, ForeignKey, Integer, String, Boolean
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class User(Base):
    """One person."""
    __tablename__ = "users"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)        # the browser sends this after login
    username: Mapped[str] = mapped_column(String(30), unique=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(200), nullable=False)  # never the password itself
    phone_key: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)  # only for the MacroDroid link
    topic: Mapped[str] = mapped_column(String(64), nullable=False)        # their private ntfy channel
    tz_offset: Mapped[int] = mapped_column(Integer, default=0, nullable=False)  # minutes, from the browser
    focus_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    phone_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class PhoneSession(Base):
    """The tracked app that is open on someone's phone right now."""
    __tablename__ = "phone_sessions"

    user_key: Mapped[str] = mapped_column(ForeignKey("users.key", ondelete="CASCADE"), primary_key=True)
    app: Mapped[str] = mapped_column(String(50), nullable=False)
    opened_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class Usage(Base):
    """Seconds spent in each app, per day."""
    __tablename__ = "usage"

    user_key: Mapped[str] = mapped_column(ForeignKey("users.key", ondelete="CASCADE"), primary_key=True)
    day: Mapped[str] = mapped_column(String(10), primary_key=True)
    app: Mapped[str] = mapped_column(String(50), primary_key=True)
    seconds: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class Rule(Base):
    # New table name, so your old "rules" table (which has no owner column) is left alone
    __tablename__ = "user_rules"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    user_key: Mapped[str] = mapped_column(ForeignKey("users.key", ondelete="CASCADE"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    # "If X" condition fields
    metric: Mapped[str] = mapped_column(String(100), nullable=False)       # e.g., "app_minutes"
    operator: Mapped[str] = mapped_column(String(20), nullable=False)      # e.g., "gte"
    threshold: Mapped[Any] = mapped_column(JSONB, nullable=False)          # e.g., 15
    context_filter: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)  # e.g., {"active_app": "instagram"}

    # Cooldown so it doesn't spam alerts
    cooldown_seconds: Mapped[int] = mapped_column(Integer, default=600, nullable=False)

    # "Do Y" action fields
    action_type: Mapped[str] = mapped_column(String(50), nullable=False)
    action_payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )

    triggers: Mapped[list["TriggerLog"]] = relationship(
        back_populates="rule", cascade="all, delete-orphan"
    )


class TriggerLog(Base):
    __tablename__ = "user_trigger_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    rule_id: Mapped[int] = mapped_column(ForeignKey("user_rules.id", ondelete="CASCADE"), nullable=False, index=True)

    # Snapshot of the incoming event that triggered the rule
    event_payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    notification_status: Mapped[str] = mapped_column(String(50), default="logged", nullable=False)

    triggered_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False, index=True
    )

    rule: Mapped["Rule"] = relationship(back_populates="triggers")
