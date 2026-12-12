import argparse
import logging
import re
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any

import pygetwindow as gw
import requests
from pynput import keyboard, mouse

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("RuleCoachTracker")

# A window title is split into parts ("Video - YouTube - Google Chrome"), and a part
# has to BE one of these names. So googling "quit instagram" doesn't count as Instagram.
APP_ALIASES: dict[str, str] = {
    "youtube": "youtube",
    "instagram": "instagram",
    "instagram photos and videos": "instagram",
    "reddit": "reddit",
    "twitter": "x",
    "x": "x",
    "netflix": "netflix",
    "facebook": "facebook",
    "visual studio code": "vscode",
    "pycharm": "pycharm",
    "chatgpt": "chatgpt",
    "claude": "claude",
    "discord": "discord",
    "whatsapp": "whatsapp",
}

# A pause longer than this ends a scrolling streak (reels have long pauses between swipes)
SCROLL_GAP_SECONDS = 60.0

@dataclass
class ActivityState:
    """Thread-safe container holding live OS telemetry."""
    lock: threading.Lock = field(default_factory=threading.Lock)
    current_app: str = "unknown"
    app_started_at: float = field(default_factory=time.time)

    # Sliding window of paste timestamps (last 5 minutes)
    paste_timestamps: deque[float] = field(default_factory=deque)

    # Continuous scroll tracking
    scroll_started_at: float | None = None
    last_scroll_at: float = 0.0
    scroll_ticks: int = 0

    # Modifier key tracking for Ctrl+V detection
    ctrl_pressed: bool = False

class DesktopSensorAgent:
    def __init__(self, api_url: str, key: str, interval: float = 5.0):
        self.events_endpoint = f"{api_url.rstrip('/')}/events"
        self.interval = interval
        self.state = ActivityState()
        self.http = requests.Session()
        self.http.headers["X-Key"] = key  # says whose rules to check
        self._running = False

    @staticmethod
    def _normalize_app_name(window_title: str) -> str:
        title = window_title.lower().strip()
        if not title:
            return "unknown"
        if re.search(r"(: r/|- reddit)", title):
            return "reddit"
        parts = [re.sub(r"^\(\d+\+?\)\s*", "", p).strip() for p in re.split(r" [-–—|•/] ", title)]
        for part in reversed(parts):
            if part in APP_ALIASES:
                return APP_ALIASES[part]
        return parts[-1][:30]

    def _get_active_app(self) -> str:
        try:
            win = gw.getActiveWindow()
            if win and win.title:
                return self._normalize_app_name(win.title)
        except Exception:
            pass
        return "unknown"

    # --- Global Keyboard Hook ---
    def _on_key_press(self, key: Any) -> None:
        now = time.time()
        with self.state.lock:
            if key in (keyboard.Key.ctrl_l, keyboard.Key.ctrl_r):
                self.state.ctrl_pressed = True
                return

            # Detect Ctrl+V (or Windows clipboard paste character '\x16')
            is_v = getattr(key, "char", None) in ("v", "V", "\x16")
            if self.state.ctrl_pressed and is_v:
                self.state.paste_timestamps.append(now)
                logger.info("📋 Paste detected in [%s]", self.state.current_app)

            # Typing resets continuous passive doomscrolling
            if self.state.scroll_started_at is not None and not self.state.ctrl_pressed:
                self.state.scroll_started_at = None
                self.state.scroll_ticks = 0

    def _on_key_release(self, key: Any) -> None:
        if key in (keyboard.Key.ctrl_l, keyboard.Key.ctrl_r):
            with self.state.lock:
                self.state.ctrl_pressed = False

    # --- Global Mouse Scroll Hook ---
    def _on_scroll(self, x: int, y: int, dx: int, dy: int) -> None:
        now = time.time()
        with self.state.lock:
            # After a long pause, start a fresh scroll session
            if self.state.scroll_started_at is None or (now - self.state.last_scroll_at) > SCROLL_GAP_SECONDS:
                self.state.scroll_started_at = now
                self.state.scroll_ticks = 0
            self.state.last_scroll_at = now
            self.state.scroll_ticks += 1

    def _collect_snapshot(self) -> dict[str, Any]:
        now = time.time()
        detected_app = self._get_active_app()

        with self.state.lock:
            # 1. Update active app & continuous duration on that app
            if detected_app != self.state.current_app:
                self.state.current_app = detected_app
                self.state.app_started_at = now

            app_minutes = round((now - self.state.app_started_at) / 60.0, 2)

            # 2. Prune pastes older than 5 minutes (300s)
            cutoff = now - 300.0
            while self.state.paste_timestamps and self.state.paste_timestamps[0] < cutoff:
                self.state.paste_timestamps.popleft()
            pastes_5min = len(self.state.paste_timestamps)

            # 3. Calculate active continuous scroll minutes
            if self.state.scroll_started_at and (now - self.state.last_scroll_at) <= SCROLL_GAP_SECONDS:
                scroll_minutes = round((now - self.state.scroll_started_at) / 60.0, 2)
            else:
                self.state.scroll_started_at = None
                self.state.scroll_ticks = 0
                scroll_minutes = 0.0

            return {
                "active_app": self.state.current_app,
                "app_minutes": app_minutes,
                "scroll_minutes": scroll_minutes,
                "paste_events_per_5min": pastes_5min,
            }

    def _push_event(self, metrics: dict[str, Any]) -> None:
        try:
            resp = self.http.post(
                self.events_endpoint,
                json={"metrics": metrics},
                timeout=4.0,
            )
            resp.raise_for_status()
            data = resp.json()
            triggered = data.get("triggered_count", 0)
            if triggered > 0:
                names = [n["rule_name"] for n in data.get("nudges", [])]
                logger.warning("🚨 RULE TRIGGERED (%d): %s | Metrics: %s", triggered, names, metrics)
            else:
                logger.info("Sent telemetry: %s", metrics)
        except requests.RequestException as exc:
            logger.error("Failed to reach backend (%s): %s", self.events_endpoint, exc)

    def start(self) -> None:
        self._running = True
        kb_listener = keyboard.Listener(
            on_press=self._on_key_press,
            on_release=self._on_key_release,
        )
        mouse_listener = mouse.Listener(on_scroll=self._on_scroll)

        kb_listener.start()
        mouse_listener.start()
        logger.info(
            "🚀 RuleCoach Sensor Agent running | Target: %s | Press Ctrl+C to stop",
            self.events_endpoint,
        )

        try:
            while self._running:
                snapshot = self._collect_snapshot()
                self._push_event(snapshot)
                time.sleep(self.interval)
        except KeyboardInterrupt:
            logger.info("Stopping RuleCoach Sensor Agent...")
        finally:
            self._running = False
            kb_listener.stop()
            mouse_listener.stop()
            self.http.close()

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="RuleCoach Windows Desktop Activity Sensor")
    parser.add_argument("--url", default="http://127.0.0.1:8000", help="Backend API base URL")
    parser.add_argument("--key", required=True, help="Your tracker key (website > Account)")
    parser.add_argument("--interval", type=float, default=5.0, help="Seconds between telemetry pushes")
    args = parser.parse_args()

    agent = DesktopSensorAgent(api_url=args.url, key=args.key, interval=args.interval)
    agent.start()
