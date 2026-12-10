import logging
import httpx
from app.config import settings

logger = logging.getLogger(__name__)


async def send_ntfy_alert(action_payload: dict) -> str:
    """
    Sends a push notification to ntfy.sh.
    Returns a status string: 'sent' or 'failed'.
    """
    topic = action_payload.get("topic") 
    if not topic:
        logger.warning("No ntfy topic configured; skipping push alert.")
        return "skipped_no_topic"

    url = f"{settings.ntfy_base_url.rstrip('/')}/{topic}"
    title = str(action_payload.get("title", "RuleCoach Alert"))
    message = str(action_payload.get("message", "A personal rule was triggered!"))

    headers = {
        "Title": title,
        "Priority": str(action_payload.get("priority", "default")),
    }

    try:
        async with httpx.AsyncClient(timeout=settings.ntfy_timeout_seconds) as client:
            response = await client.post(url, content=message.encode("utf-8"), headers=headers)
            response.raise_for_status()
        return "sent"
    except httpx.HTTPError as exc:
        logger.error("Failed to send ntfy notification to %s: %s", url, exc)
        return "failed"
