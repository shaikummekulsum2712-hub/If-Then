import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.database import Base, get_db
from app.main import app
import app.engine as engine_module

# 1. Create a temporary database in RAM (never touches Supabase!)
TEST_DB_URL = "sqlite+aiosqlite:///:memory:"
test_engine = create_async_engine(TEST_DB_URL)
TestSessionLocal = async_sessionmaker(bind=test_engine, class_=AsyncSession, expire_on_commit=False)

async def override_get_db():
    async with TestSessionLocal() as session:
        yield session

@pytest.fixture(autouse=True)
async def setup_test_db():
    # Create fresh tables before each test
    async with test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    app.dependency_overrides[get_db] = override_get_db
    yield
    # Drop tables and clear overrides after each test
    app.dependency_overrides.clear()
    async with test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)

async def test_full_rule_trigger_and_cooldown(monkeypatch):
    # 2. Mock ntfy push so tests don't hit the real internet or buzz your phone
    sent_alerts = []

    async def fake_send_ntfy(payload: dict) -> str:
        sent_alerts.append(payload)
        return "sent"

    monkeypatch.setattr(engine_module, "send_ntfy_alert", fake_send_ntfy)

    # 3. Use httpx AsyncClient with ASGITransport to call FastAPI directly in Python
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # Verify blank startup (0 predefined rules)
        res_empty = await client.get("/rules")
        assert res_empty.status_code == 200
        assert res_empty.json() == []

        # Create a user-defined rule
        rule_payload = {
            "name": "Stop Doomscrolling",
            "metric": "scroll_minutes",
            "operator": "gte",
            "threshold": 15,
            "cooldown_seconds": 300,
            "action_type": "ntfy_push",
            "action_payload": {"title": "Alert", "message": "Stop scrolling!"},
        }
        res_create = await client.post("/rules", json=rule_payload)
        assert res_create.status_code == 201

        # Send matching event -> should trigger once and call fake ntfy
        res_event_1 = await client.post("/events", json={"metrics": {"scroll_minutes": 20}})
        assert res_event_1.status_code == 200
        assert res_event_1.json()["triggered_count"] == 1
        assert len(sent_alerts) == 1

        # Send same event immediately -> cooldown should block it!
        res_event_2 = await client.post("/events", json={"metrics": {"scroll_minutes": 25}})
        assert res_event_2.status_code == 200
        assert res_event_2.json()["triggered_count"] == 0
        assert len(sent_alerts) == 1  # Still 1, no duplicate alert!
