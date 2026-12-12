from datetime import datetime
from typing import Any, Literal
from pydantic import BaseModel, ConfigDict, Field


# Allowed operators & actions (rejects typos automatically!)
AllowedOperator = Literal["eq", "neq", "gt", "gte", "lt", "lte", "in"]
AllowedAction = Literal["ntfy_push", "db_nudge"]


# 1. Rule Schemas
class RuleCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=100, examples=["Stop Doomscrolling"])
    is_active: bool = True

    # "If X" condition
    metric: str = Field(..., min_length=1, max_length=100, examples=["scroll_minutes"])
    operator: AllowedOperator = Field(..., examples=["gte"])
    threshold: int | float | str | bool | list[Any] = Field(..., examples=[15])
    context_filter: dict[str, Any] | None = Field(
        default=None, examples=[{"session_mode": "study"}]
    )

    # Cooldown
    cooldown_seconds: int = Field(default=600, ge=60, le=86400, examples=[600])

    # "Do Y" action
    action_type: AllowedAction = Field(..., examples=["ntfy_push"])
    action_payload: dict[str, Any] = Field(
        ...,
        examples=[{"title": "Scroll Alert", "message": "15+ mins scrolled. Take a break!"}],
    )


class RuleResponse(RuleCreate):
    id: int
    created_at: datetime

    # Lets Pydantic read data directly from SQLAlchemy ORM objects
    model_config = ConfigDict(from_attributes=True)


# 2. Incoming Event Schema (POST /events)
class EventIn(BaseModel):
    # Flexible JSON dictionary of metrics (e.g., {"scroll_minutes": 20, "session_mode": "study"})
    metrics: dict[str, Any] = Field(
        ...,
        min_length=1,
        examples=[{"scroll_minutes": 20, "active_app": "youtube", "session_mode": "study"}],
    )


# 3. Output Schemas (What FastAPI sends back)
class TriggeredNudge(BaseModel):
    rule_id: int
    rule_name: str
    action_type: str
    action_payload: dict[str, Any]
    notification_status: str


class EventEvaluationResponse(BaseModel):
    evaluated_rules: int
    triggered_count: int
    nudges: list[TriggeredNudge]


class TriggerLogResponse(BaseModel):
    id: int
    rule_id: int
    rule_name: str
    message: str
    event_payload: dict[str, Any]
    notification_status: str
    triggered_at: datetime

    model_config = ConfigDict(from_attributes=True)


# 4. Accounts
class LoginIn(BaseModel):
    username: str = Field(..., min_length=3, max_length=30, pattern=r"^[A-Za-z0-9_.]+$")
    password: str = Field(..., min_length=8, max_length=100)


class SignupIn(LoginIn):
    tz_offset: int = Field(default=0, ge=-900, le=900)  # JS getTimezoneOffset()


class FocusIn(BaseModel):
    on: bool
