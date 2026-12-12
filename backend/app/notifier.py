import logging
import httpx
from app.config import settings

logger = logging.getLogger(__name__)


async def send_ntfy_alert(topic: str, title: str, message: str) -> str:
    """
    Sends a push notification through ntfy.sh to one person's topic.
    Returns a status string: 'sent' or 'failed'.
    """
    # Sent as JSON (not headers) so emoji and Hindi/Urdu text don't crash it
    body = {"topic": topic, "title": title[:100], "message": message[:500], "priority": 4}

    try:
        async with httpx.AsyncClient(timeout=settings.ntfy_timeout_seconds) as client:
            response = await client.post(settings.ntfy_base_url, json=body)
            response.raise_for_status()
        return "sent"
    except httpx.HTTPError as exc:
        logger.error("Failed to send ntfy notification: %s", exc)
        return "failed"
