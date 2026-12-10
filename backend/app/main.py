import logging
from contextlib import asynccontextmanager
from fastapi import Depends, FastAPI, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import desc, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import Base, engine, get_db
from app.engine import process_event
from app.models import Rule, TriggerLog
from app.schemas import (
    EventEvaluationResponse,
    EventIn,
    RuleCreate,
    RuleResponse,
    TriggerLogResponse,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Creates your tables in Supabase automatically if they don't exist yet
    # Notice: NO predefined rules are inserted—the database starts empty!
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    logger.info("RuleCoach started and database tables verified.")
    yield
    await engine.dispose()


app = FastAPI(title=settings.app_name, lifespan=lifespan)

# Allows your separate frontend/ HTML/JS page to call this API
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
async def health_check(db: AsyncSession = Depends(get_db)):
    """Verifies the API and Supabase database are reachable."""
    await db.execute(text("SELECT 1"))
    return {"status": "ok", "service": settings.app_name}


@app.post("/rules", response_model=RuleResponse, status_code=status.HTTP_201_CREATED)
async def create_rule(rule_in: RuleCreate, db: AsyncSession = Depends(get_db)):
    """Creates a new user-defined rule (If X, do Y)."""
    new_rule = Rule(**rule_in.model_dump())
    db.add(new_rule)
    await db.commit()
    await db.refresh(new_rule)
    logger.info("Created rule id=%s name=%s", new_rule.id, new_rule.name)
    return new_rule


@app.get("/rules", response_model=list[RuleResponse])
async def list_rules(db: AsyncSession = Depends(get_db)):
    """Lists all user-defined rules."""
    result = await db.execute(select(Rule).order_by(Rule.id))
    return result.scalars().all()


@app.delete("/rules/{rule_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_rule(rule_id: int, db: AsyncSession = Depends(get_db)):
    """Deletes a rule by ID."""
    rule = await db.get(Rule, rule_id)
    if not rule:
        raise HTTPException(status_code=404, detail="Rule not found")
    await db.delete(rule)
    await db.commit()


@app.post("/events", response_model=EventEvaluationResponse)
async def ingest_event(event: EventIn, db: AsyncSession = Depends(get_db)):
    """Receives an activity event, evaluates rules, and executes actions."""
    evaluated_count, nudges = await process_event(db, event.metrics)
    return EventEvaluationResponse(
        evaluated_rules=evaluated_count,
        triggered_count=len(nudges),
        nudges=nudges,
    )


@app.get("/nudges", response_model=list[TriggerLogResponse])
async def list_nudges(limit: int = 20, db: AsyncSession = Depends(get_db)):
    """Fetches recent triggered alerts/nudges from PostgreSQL."""
    stmt = select(TriggerLog).order_by(desc(TriggerLog.triggered_at)).limit(limit)
    result = await db.execute(stmt)
    return result.scalars().all()
