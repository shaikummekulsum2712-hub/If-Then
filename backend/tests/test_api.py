from datetime import datetime, timedelta, timezone

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.database import Base, get_db
from app.main import app
from app.models import PhoneSession
import app.engine as engine_module

# A temporary database in RAM (never touches Supabase)
test_engine = create_async_engine("sqlite+aiosqlite:///:memory:")
TestSessionLocal = async_sessionmaker(bind=test_engine, class_=AsyncSession, expire_on_commit=False)


async def override_get_db():
    async with TestSessionLocal() as session:
        yield session


@pytest.fixture(autouse=True)
async def setup_test_db():
    async with test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    app.dependency_overrides[get_db] = override_get_db
    yield
    app.dependency_overrides.clear()
    async with test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)


@pytest.fixture
def sent(monkeypatch):
    """Catches pushes so tests don't buzz a real phone."""
    alerts = []

    async def fake_send(topic, title, message):
        alerts.append((topic, message))
        return "sent"

    monkeypatch.setattr(engine_module, "send_ntfy_alert", fake_send)
    return alerts


@pytest.fixture
async def client():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


async def signup(client, username="umme"):
    res = await client.post("/signup", json={"username": username, "password": "password123", "tz_offset": -330})
    headers = {"X-Key": res.json()["key"]}
    me = (await client.get("/me", headers=headers)).json()
    return me["phone_key"], headers, me["topic"]


def rule(**changes):
    return {
        "name": "Insta", "metric": "app_minutes", "operator": "gte", "threshold": 10,
        "context_filter": {"active_app": "instagram"}, "cooldown_seconds": 600,
        "action_type": "ntfy_push", "action_payload": {"message": "Stop scrolling!"},
        **changes,
    }


async def pretend_opened(headers, minutes):
    async with TestSessionLocal() as db:
        session = await db.get(PhoneSession, headers["X-Key"])
        session.opened_at = datetime.now(timezone.utc) - timedelta(minutes=minutes)
        await db.commit()


async def run_timer():
    async with TestSessionLocal() as db:
        await engine_module.tick(db)


async def test_phone_nudges_after_time_and_respects_cooldown(client, sent):
    key, headers, topic = await signup(client)
    await client.post("/rules", json=rule(), headers=headers)

    await client.get(f"/phone/{key}?state=open&app=Instagram")
    await run_timer()
    assert sent == []  # just opened

    await pretend_opened(headers, 11)
    await run_timer()
    await run_timer()
    assert sent == [(topic, "Stop scrolling!")]  # once, not twice


async def test_close_stops_timer_and_counts_today(client, sent):
    key, headers, _ = await signup(client)
    await client.post("/rules", json=rule(), headers=headers)
    await client.get(f"/phone/{key}?state=open&app=instagram")
    await pretend_opened(headers, 5)
    await client.get(f"/phone/{key}?state=close")
    await run_timer()

    assert sent == []
    me = (await client.get("/me", headers=headers)).json()
    assert me["open_app"] is None
    assert me["today"]["instagram"] == pytest.approx(5, abs=0.2)


async def test_late_close_does_not_kill_the_next_app(client, sent):
    key, headers, _ = await signup(client)
    await client.get(f"/phone/{key}?state=open&app=youtube")
    await client.get(f"/phone/{key}?state=close")  # arrives straight after "open"
    assert (await client.get("/me", headers=headers)).json()["open_app"] == "youtube"


async def test_open_rule_fires_immediately_and_focus_only_works(client, sent):
    key, headers, _ = await signup(client)
    await client.post("/rules", headers=headers, json=rule(
        threshold=0, context_filter={"active_app": "instagram", "session_mode": "study"}))

    await client.get(f"/phone/{key}?state=open&app=instagram")
    assert sent == []  # not focusing
    await client.post("/focus", json={"on": True}, headers=headers)
    await run_timer()
    assert len(sent) == 1


async def test_people_cannot_see_or_delete_each_others_rules(client, sent):
    _, mine, _ = await signup(client)
    _, theirs, _ = await signup(client, "friend")
    rule_id = (await client.post("/rules", json=rule(), headers=mine)).json()["id"]

    assert (await client.get("/rules", headers=theirs)).json() == []
    assert (await client.delete(f"/rules/{rule_id}", headers=theirs)).status_code == 404
    assert (await client.get("/rules", headers={"X-Key": "nope"})).status_code == 401
    assert (await client.delete(f"/rules/{rule_id}", headers=mine)).status_code == 204


async def test_tab_left(client, sent):
    _, headers, _ = await signup(client)
    await client.post("/rules", headers=headers, json=rule(
        metric="tab_left", operator="eq", threshold=True, context_filter={"session_mode": "study"}))
    await client.post("/focus", json={"on": True}, headers=headers)
    res = await client.post("/events", json={"metrics": {"tab_left": True}}, headers=headers)
    assert res.json()["triggered_count"] == 1


async def test_login(client):
    await signup(client)
    good = {"username": "Umme", "password": "password123"}
    assert (await client.post("/login", json=good)).status_code == 200
    assert (await client.post("/signup", json=good)).status_code == 409  # name taken

    bad = {"username": "umme", "password": "wrongpassword"}
    for _ in range(5):
        assert (await client.post("/login", json=bad)).status_code == 401
    assert (await client.post("/login", json=good)).status_code == 429  # locked for a bit


async def test_phone_link_cannot_be_used_to_log_in(client):
    phone_key, _, _ = await signup(client)
    assert (await client.get("/rules", headers={"X-Key": phone_key})).status_code == 401
