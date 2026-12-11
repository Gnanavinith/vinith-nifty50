"""Telegram Bot API notifier supporting open multi-user subscriptions and 1 msg/sec throttling."""

from __future__ import annotations

import asyncio
import logging
import time
from typing import TYPE_CHECKING, Any

import httpx

from nifty_engine.config import TelegramConfig
from nifty_engine.engine.signals import Signal, SignalEvent

if TYPE_CHECKING:
    from nifty_engine.storage.db import SignalDatabase

logger = logging.getLogger(__name__)


def format_signal_message(sig: Signal, mode: str = "paper") -> str:
    """Format one-line summary + structured details for a new NIFTY 50 signal."""
    one_liner = (
        f"{sig.strategy} | {sig.direction} | {sig.entry:.2f} | {sig.sl:.2f} | "
        f"{sig.tp1:.2f} | {sig.tp2:.2f} | {sig.rr_tp2:.2f} | {sig.score} | {sig.lots}"
    )
    qty_units = sig.lots * sig.lot_size
    lines = [
        one_liner,
        "----------------------------------------",
        f"[{mode.upper()} - SIGNAL ONLY] NIFTY 50 ({sig.timeframe})",
        f"ID: {sig.signal_id} | Time: {sig.created_at.strftime('%Y-%m-%d %H:%M IST')}",
        f"Strategy : {sig.strategy}",
        f"Direction: {sig.direction}",
        f"Entry    : {sig.entry:.2f}",
        f"Stop Loss: {sig.sl:.2f}",
        f"Target 1 : {sig.tp1:.2f}",
        f"Target 2 : {sig.tp2:.2f}",
        f"R:R (TP2): 1:{sig.rr_tp2:.2f} | Score: {sig.score}/100",
        f"Size     : {sig.lots} lot(s) ({qty_units} qty, risk {sig.risk_pct*100:.1f}%)",
        f"Notes    : {sig.reason}",
    ]
    if "exit_plan" in sig.metadata:
        lines.append(f"Exit Plan: {sig.metadata['exit_plan']}")
    if "warning" in sig.metadata:
        lines.append(f"{sig.metadata['warning']}")
    return "\n".join(lines)


class TelegramNotifier:
    """Fault-tolerant Telegram broadcaster capped at <= 1 message per second."""

    def __init__(
        self,
        config: TelegramConfig,
        mode: str = "paper",
        http_client: httpx.AsyncClient | None = None,
        db: SignalDatabase | None = None,
    ) -> None:
        self.cfg = config
        self.mode = mode
        self._client = http_client
        self.db = db
        self._lock = asyncio.Lock()
        self._last_sent_monotonic: float = 0.0

    @property
    def is_configured(self) -> bool:
        return bool(self.cfg.enabled and self.cfg.bot_token and (self.cfg.chat_id or self.db is not None))

    def _configured_chat_ids(self) -> list[str]:
        return [c.strip() for c in str(self.cfg.chat_id or "").split(",") if c.strip()]

    def get_recipients(self) -> list[str]:
        """Return deduplicated list of active subscriber chat IDs plus configured fallback chat IDs."""
        seen: list[str] = []
        if self.db is not None:
            for cid in self.db.get_active_subscribers():
                if cid and cid not in seen:
                    seen.append(cid)
        for cid in self._configured_chat_ids():
            if cid not in seen:
                seen.append(cid)
        return seen

    async def _post_message(self, chat_id: str, text: str) -> tuple[bool, bool]:
        """Send one message honoring rate limit. Returns (sent_ok, permanently_blocked)."""
        async with self._lock:
            elapsed = time.monotonic() - self._last_sent_monotonic
            wait_for = self.cfg.rate_limit_seconds - elapsed
            if wait_for > 0:
                await asyncio.sleep(wait_for)

            url = f"https://api.telegram.org/bot{self.cfg.bot_token}/sendMessage"
            payload = {
                "chat_id": str(chat_id),
                "text": text,
                "disable_web_page_preview": True,
            }
            if self._client is not None:
                resp = await self._client.post(
                    url, json=payload, timeout=self.cfg.timeout_seconds
                )
            else:
                async with httpx.AsyncClient(timeout=self.cfg.timeout_seconds) as client:
                    resp = await client.post(url, json=payload)

            self._last_sent_monotonic = time.monotonic()
            if resp.status_code == 200:
                return True, False

            body_lower = resp.text.lower()
            blocked = resp.status_code in (400, 403) and (
                "blocked" in body_lower
                or "chat not found" in body_lower
                or "user is deactivated" in body_lower
                or "kicked" in body_lower
            )
            logger.warning(
                "Telegram API HTTP %s for chat %s: %s", resp.status_code, chat_id, resp.text
            )
            return False, blocked

    async def handle_update(self, update: dict[str, Any]) -> str | None:
        """Process one incoming Telegram Update (/start, /subscribe, /stop, /unsubscribe, /status)."""
        msg = (
            update.get("message")
            or update.get("channel_post")
            or update.get("my_chat_member")
            or {}
        )
        chat = msg.get("chat") or {}
        raw_cid = chat.get("id")
        if raw_cid is None:
            return None
        chat_id = str(raw_cid)
        username = str(chat.get("username") or (msg.get("from") or {}).get("username") or "")
        first_name = str(
            chat.get("first_name")
            or chat.get("title")
            or (msg.get("from") or {}).get("first_name")
            or ""
        )
        text = str(msg.get("text") or "").strip()
        cmd = text.split()[0].split("@")[0].lower() if text else ""

        # Check my_chat_member left/kicked
        new_status = str((update.get("my_chat_member") or {}).get("new_chat_member", {}).get("status", ""))
        if new_status in ("left", "kicked") or cmd in ("/stop", "/unsubscribe"):
            if self.db is not None:
                self.db.upsert_subscriber(
                    chat_id=chat_id,
                    username=username,
                    first_name=first_name,
                    active=False,
                )
            if cmd in ("/stop", "/unsubscribe"):
                await self._safe_reply(
                    chat_id,
                    "Unsubscribed from NIFTY 50 Signal Engine alerts. Send /start anytime to rejoin.",
                )
            return chat_id

        if cmd in ("/start", "/subscribe") or new_status in ("member", "administrator") or not cmd:
            if self.db is not None:
                self.db.upsert_subscriber(
                    chat_id=chat_id,
                    username=username,
                    first_name=first_name,
                    active=True,
                )
            if not self.cfg.chat_id:
                self.cfg.chat_id = chat_id
            if cmd in ("/start", "/subscribe"):
                await self._safe_reply(
                    chat_id,
                    "Subscribed to NIFTY 50 Signal Engine alerts (Phase 1 signal-only). "
                    "You will receive live entries, targets, SL updates, and expiries. "
                    "Send /stop anytime to unsubscribe.",
                )
            return chat_id

        if cmd == "/status":
            sub_count = len(self.get_recipients())
            await self._safe_reply(
                chat_id,
                f"NIFTY 50 Signal Engine active ({self.mode.upper()} mode, Phase 1 signal-only). "
                f"Active subscribers: {sub_count}.",
            )
            return chat_id

        return chat_id

    async def _safe_reply(self, chat_id: str, text: str) -> None:
        try:
            await self._post_message(chat_id, text)
        except Exception as exc:
            logger.debug("Subscriber reply failed for %s: %s", chat_id, exc)

    async def sync_subscribers(self) -> list[str]:
        """Poll Telegram getUpdates for new /start or /stop subscribers. Never raises."""
        if not (self.cfg.enabled and self.cfg.bot_token):
            return self.get_recipients()

        offset: int | None = None
        if self.db is not None:
            saved_offset = self.db.get_meta("telegram_update_offset")
            if saved_offset and saved_offset.isdigit():
                offset = int(saved_offset)

        try:
            params: dict[str, Any] = {"timeout": 0, "limit": 50}
            if offset is not None:
                params["offset"] = offset
            url = f"https://api.telegram.org/bot{self.cfg.bot_token}/getUpdates"

            if self._client is not None:
                resp = await self._client.get(url, params=params, timeout=self.cfg.timeout_seconds)
            else:
                async with httpx.AsyncClient(timeout=self.cfg.timeout_seconds) as client:
                    resp = await client.get(url, params=params)

            if resp.status_code != 200:
                logger.warning("Telegram getUpdates HTTP %s: %s", resp.status_code, resp.text)
                return self.get_recipients()

            data = resp.json()
            updates = data.get("result") or []
            max_uid: int | None = None
            for item in updates:
                await self.handle_update(item)
                uid = item.get("update_id")
                if isinstance(uid, int) and (max_uid is None or uid > max_uid):
                    max_uid = uid

            if max_uid is not None and self.db is not None:
                self.db.set_meta("telegram_update_offset", str(max_uid + 1))
        except Exception as exc:
            logger.debug("Telegram subscriber sync skipped: %s", exc)

        return self.get_recipients()

    async def send_text(self, text: str) -> bool:
        """Broadcast plain-text alert to all active subscribers. Never raises on failure."""
        if not self.is_configured:
            logger.debug("Telegram disabled or unconfigured; skipping message:\n%s", text)
            return False

        recipients = self.get_recipients()
        if not recipients:
            logger.debug("No Telegram subscribers configured; skipping message.")
            return False

        configured_ids = set(self._configured_chat_ids())
        any_sent = False
        for cid in recipients:
            try:
                ok, blocked = await self._post_message(cid, text)
                if ok:
                    any_sent = True
                elif blocked and self.db is not None and cid not in configured_ids:
                    self.db.upsert_subscriber(chat_id=cid, active=False)
            except Exception as exc:
                logger.warning("Telegram notification failed for %s (isolated): %s", cid, exc)
        return any_sent

    async def send_signal(self, signal: Signal) -> bool:
        return await self.send_text(format_signal_message(signal, mode=self.mode))

    async def send_event(self, event: SignalEvent) -> bool:
        msg = f"[{event.timestamp.strftime('%H:%M IST')}] {event.message} (ID: {event.signal_id})"
        return await self.send_text(msg)
