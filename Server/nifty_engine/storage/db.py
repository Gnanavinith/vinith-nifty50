"""SQLite and MongoDB persistence for NIFTY 50 signals, closed trades, and equity logs."""

from __future__ import annotations

import json
import logging
import sqlite3
from datetime import date, datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pandas as pd

from nifty_engine.engine.signals import Signal, SignalStatus

if TYPE_CHECKING:
    from nifty_engine.config import AppConfig

logger = logging.getLogger(__name__)


def _signal_to_mongo_doc(sig: Signal) -> dict[str, Any]:
    """Serialize a Signal into a MongoDB document tagged for NIFTY 50."""
    return {
        "signal_id": sig.signal_id,
        "instrument": "NIFTY 50",
        "trading_date": sig.created_at.date().isoformat(),
        "strategy": sig.strategy,
        "direction": sig.direction,
        "timeframe": sig.timeframe,
        "created_at": sig.created_at.isoformat(),
        "entry": float(sig.entry),
        "sl": float(sig.sl),
        "effective_sl": float(sig.effective_sl if sig.effective_sl is not None else sig.sl),
        "tp1": float(sig.tp1),
        "tp2": float(sig.tp2),
        "rr_tp2": float(sig.rr_tp2),
        "score": int(sig.score),
        "risk_pct": float(sig.risk_pct),
        "lots": int(sig.lots),
        "lot_size": int(sig.lot_size),
        "status": sig.status.value,
        "entry_touched_at": sig.entry_touched_at.isoformat() if sig.entry_touched_at else None,
        "tp1_hit_at": sig.tp1_hit_at.isoformat() if sig.tp1_hit_at else None,
        "closed_at": sig.closed_at.isoformat() if sig.closed_at else None,
        "close_price": float(sig.close_price) if sig.close_price is not None else None,
        "realized_r": float(sig.realized_r) if sig.realized_r is not None else None,
        "pnl_inr": float(sig.pnl_inr) if sig.pnl_inr is not None else None,
        "reason": sig.reason,
        "metadata": sig.metadata or {},
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }


def _mongo_doc_to_signal(doc: dict[str, Any]) -> Signal:
    """Reconstruct a Signal from a MongoDB document."""
    return Signal(
        signal_id=str(doc["signal_id"]),
        strategy=str(doc["strategy"]),
        direction=str(doc["direction"]),
        timeframe=str(doc["timeframe"]),
        created_at=pd.Timestamp(doc["created_at"]),
        entry=float(doc["entry"]),
        sl=float(doc["sl"]),
        effective_sl=float(doc.get("effective_sl", doc["sl"])),
        tp1=float(doc["tp1"]),
        tp2=float(doc["tp2"]),
        rr_tp2=float(doc["rr_tp2"]),
        score=int(doc["score"]),
        risk_pct=float(doc["risk_pct"]),
        lots=int(doc["lots"]),
        lot_size=int(doc["lot_size"]),
        status=SignalStatus(str(doc["status"])),
        entry_touched_at=pd.Timestamp(doc["entry_touched_at"]) if doc.get("entry_touched_at") else None,
        tp1_hit_at=pd.Timestamp(doc["tp1_hit_at"]) if doc.get("tp1_hit_at") else None,
        closed_at=pd.Timestamp(doc["closed_at"]) if doc.get("closed_at") else None,
        close_price=float(doc["close_price"]) if doc.get("close_price") is not None else None,
        realized_r=float(doc["realized_r"]) if doc.get("realized_r") is not None else None,
        pnl_inr=float(doc["pnl_inr"]) if doc.get("pnl_inr") is not None else None,
        reason=str(doc.get("reason") or ""),
        metadata=dict(doc.get("metadata") or {}),
    )


class MongoSignalStore:
    """Dedicated NIFTY 50 collections inside MongoDB Atlas."""

    def __init__(
        self,
        uri: str,
        db_name: str = "complete_trade_auto",
        signals_collection: str = "nifty50_signals",
        trades_collection: str = "nifty50_trades",
        equity_collection: str = "nifty50_equity_logs",
        subscribers_collection: str = "nifty50_telegram_subscribers",
        client: Any = None,
    ) -> None:
        if client is None:
            from pymongo import MongoClient

            client = MongoClient(uri, serverSelectionTimeoutMS=5000)

        self.client = client
        self.db_name = db_name
        self.collection_names = {
            "signals": signals_collection,
            "trades": trades_collection,
            "equity_logs": equity_collection,
            "subscribers": subscribers_collection,
        }
        self.db = self.client[db_name]
        self.signals = self.db[signals_collection]
        self.trades = self.db[trades_collection]
        self.equity = self.db[equity_collection]
        self.subscribers = self.db[subscribers_collection]
        self.connected = False

    def ensure_collections(self) -> bool:
        """Create dedicated nifty50_* collections and indexes if not yet present."""
        try:
            existing = set(self.db.list_collection_names())
            for col_name in self.collection_names.values():
                if col_name not in existing:
                    try:
                        self.db.create_collection(col_name)
                    except Exception:
                        pass

            self.signals.create_index("signal_id", unique=True)
            self.signals.create_index([("trading_date", 1), ("status", 1)])
            self.signals.create_index([("created_at", -1)])

            self.trades.create_index("signal_id", unique=True)
            self.trades.create_index([("closed_at", -1)])

            self.equity.create_index([("trading_date", 1), ("recorded_at", -1)])
            self.subscribers.create_index("chat_id", unique=True)

            self.connected = True
            return True
        except Exception as exc:
            logger.warning("MongoDB ensure_collections failed (using SQLite cache): %s", exc)
            self.connected = False
            return False

    def upsert_signal(self, sig: Signal) -> None:
        doc = _signal_to_mongo_doc(sig)
        try:
            self.signals.update_one(
                {"signal_id": sig.signal_id},
                {"$set": doc},
                upsert=True,
            )
            self.connected = True
        except Exception as exc:
            logger.warning("MongoDB upsert_signal failed for %s: %s", sig.signal_id, exc)

    def upsert_trade(self, sig: Signal) -> None:
        if sig.closed_at is None:
            return
        doc = _signal_to_mongo_doc(sig)
        try:
            self.trades.update_one(
                {"signal_id": sig.signal_id},
                {"$set": doc},
                upsert=True,
            )
        except Exception as exc:
            logger.warning("MongoDB upsert_trade failed for %s: %s", sig.signal_id, exc)

    def log_equity(
        self,
        trading_date: str,
        realized_pnl_inr: float,
        realized_r: float | None,
        signal_id: str,
        status: str,
    ) -> None:
        try:
            self.equity.insert_one(
                {
                    "instrument": "NIFTY 50",
                    "trading_date": trading_date,
                    "signal_id": signal_id,
                    "status": status,
                    "realized_r": realized_r,
                    "pnl_inr": float(realized_pnl_inr),
                    "recorded_at": datetime.now(timezone.utc).isoformat(),
                }
            )
        except Exception as exc:
            logger.warning("MongoDB log_equity failed for %s: %s", signal_id, exc)

    def upsert_subscriber(
        self,
        chat_id: str,
        label: str = "subscriber",
        username: str = "",
        first_name: str = "",
        active: bool = True,
    ) -> None:
        if not chat_id:
            return
        try:
            self.subscribers.update_one(
                {"chat_id": str(chat_id)},
                {
                    "$set": {
                        "chat_id": str(chat_id),
                        "instrument": "NIFTY 50",
                        "label": label,
                        "username": username,
                        "first_name": first_name,
                        "active": bool(active),
                        "updated_at": datetime.now(timezone.utc).isoformat(),
                    },
                    "$setOnInsert": {
                        "subscribed_at": datetime.now(timezone.utc).isoformat(),
                    },
                },
                upsert=True,
            )
        except Exception as exc:
            logger.warning("MongoDB upsert_subscriber failed: %s", exc)

    def list_subscribers(self, active_only: bool = True) -> list[dict[str, Any]]:
        try:
            query: dict[str, Any] = {"active": True} if active_only else {}
            return list(self.subscribers.find(query))
        except Exception as exc:
            logger.warning("MongoDB list_subscribers failed: %s", exc)
            return []

    def list_signals(self, limit: int = 100, trading_date: date | None = None) -> list[Signal]:
        try:
            query: dict[str, Any] = {}
            if trading_date is not None:
                query["trading_date"] = trading_date.isoformat()
            cursor = self.signals.find(query).sort("created_at", -1).limit(limit)
            return [_mongo_doc_to_signal(doc) for doc in cursor]
        except Exception as exc:
            logger.warning("MongoDB list_signals failed: %s", exc)
            return []


class SignalDatabase:
    """SQLite signal ledger with optional dedicated MongoDB mirror."""

    def __init__(
        self,
        db_path: str | Path,
        mongo_store: MongoSignalStore | None = None,
    ) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.mongo_store = mongo_store
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS signals (
                    signal_id TEXT PRIMARY KEY,
                    trading_date TEXT NOT NULL,
                    strategy TEXT NOT NULL,
                    direction TEXT NOT NULL,
                    timeframe TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    entry REAL NOT NULL,
                    sl REAL NOT NULL,
                    effective_sl REAL NOT NULL,
                    tp1 REAL NOT NULL,
                    tp2 REAL NOT NULL,
                    rr_tp2 REAL NOT NULL,
                    score INTEGER NOT NULL,
                    risk_pct REAL NOT NULL,
                    lots INTEGER NOT NULL,
                    lot_size INTEGER NOT NULL,
                    status TEXT NOT NULL,
                    entry_touched_at TEXT,
                    tp1_hit_at TEXT,
                    closed_at TEXT,
                    close_price REAL,
                    realized_r REAL,
                    pnl_inr REAL,
                    reason TEXT,
                    metadata_json TEXT
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_signals_date_status ON signals(trading_date, status)"
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS engine_meta (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS telegram_subscribers (
                    chat_id TEXT PRIMARY KEY,
                    username TEXT,
                    first_name TEXT,
                    label TEXT,
                    active INTEGER NOT NULL DEFAULT 1,
                    subscribed_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )

    def _insert_sqlite(self, sig: Signal, replace: bool = False) -> None:
        verb = "INSERT OR REPLACE" if replace else "INSERT"
        with self._connect() as conn:
            conn.execute(
                f"""
                {verb} INTO signals (
                    signal_id, trading_date, strategy, direction, timeframe, created_at,
                    entry, sl, effective_sl, tp1, tp2, rr_tp2, score, risk_pct, lots,
                    lot_size, status, entry_touched_at, tp1_hit_at, closed_at,
                    close_price, realized_r, pnl_inr, reason, metadata_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    sig.signal_id,
                    sig.created_at.date().isoformat(),
                    sig.strategy,
                    sig.direction,
                    sig.timeframe,
                    sig.created_at.isoformat(),
                    sig.entry,
                    sig.sl,
                    sig.effective_sl if sig.effective_sl is not None else sig.sl,
                    sig.tp1,
                    sig.tp2,
                    sig.rr_tp2,
                    sig.score,
                    sig.risk_pct,
                    sig.lots,
                    sig.lot_size,
                    sig.status.value,
                    sig.entry_touched_at.isoformat() if sig.entry_touched_at else None,
                    sig.tp1_hit_at.isoformat() if sig.tp1_hit_at else None,
                    sig.closed_at.isoformat() if sig.closed_at else None,
                    sig.close_price,
                    sig.realized_r,
                    sig.pnl_inr,
                    sig.reason,
                    json.dumps(sig.metadata, default=str),
                ),
            )

    def insert_signal(self, sig: Signal) -> None:
        self._insert_sqlite(sig, replace=False)
        if self.mongo_store is not None:
            self.mongo_store.upsert_signal(sig)

    def update_signal(self, sig: Signal) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE signals SET
                    status = ?,
                    effective_sl = ?,
                    entry_touched_at = ?,
                    tp1_hit_at = ?,
                    closed_at = ?,
                    close_price = ?,
                    realized_r = ?,
                    pnl_inr = ?
                WHERE signal_id = ?
                """,
                (
                    sig.status.value,
                    sig.effective_sl if sig.effective_sl is not None else sig.sl,
                    sig.entry_touched_at.isoformat() if sig.entry_touched_at else None,
                    sig.tp1_hit_at.isoformat() if sig.tp1_hit_at else None,
                    sig.closed_at.isoformat() if sig.closed_at else None,
                    sig.close_price,
                    sig.realized_r,
                    sig.pnl_inr,
                    sig.signal_id,
                ),
            )
        if self.mongo_store is not None:
            self.mongo_store.upsert_signal(sig)
            if sig.closed_at is not None:
                self.mongo_store.upsert_trade(sig)
                self.mongo_store.log_equity(
                    trading_date=sig.created_at.date().isoformat(),
                    realized_pnl_inr=float(sig.pnl_inr or 0.0),
                    realized_r=sig.realized_r,
                    signal_id=sig.signal_id,
                    status=sig.status.value,
                )

    def sync_from_mongo(self, limit: int = 200) -> int:
        """Pull NIFTY 50 signals & subscribers from MongoDB into SQLite so restarts preserve cloud state."""
        if self.mongo_store is None:
            return 0
        synced = 0
        for sig in self.mongo_store.list_signals(limit=limit):
            self._insert_sqlite(sig, replace=True)
            synced += 1
        for sub in self.mongo_store.list_subscribers(active_only=False):
            cid = str(sub.get("chat_id") or "").strip()
            if cid:
                self._upsert_subscriber_sqlite(
                    chat_id=cid,
                    username=str(sub.get("username") or ""),
                    first_name=str(sub.get("first_name") or ""),
                    label=str(sub.get("label") or "subscriber"),
                    active=bool(sub.get("active", True)),
                )
        return synced

    def _upsert_subscriber_sqlite(
        self,
        chat_id: str,
        username: str = "",
        first_name: str = "",
        label: str = "subscriber",
        active: bool = True,
    ) -> None:
        now_iso = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO telegram_subscribers (
                    chat_id, username, first_name, label, active, subscribed_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(chat_id) DO UPDATE SET
                    username = CASE WHEN excluded.username != '' THEN excluded.username ELSE telegram_subscribers.username END,
                    first_name = CASE WHEN excluded.first_name != '' THEN excluded.first_name ELSE telegram_subscribers.first_name END,
                    label = COALESCE(excluded.label, telegram_subscribers.label),
                    active = excluded.active,
                    updated_at = excluded.updated_at
                """,
                (str(chat_id), username, first_name, label, 1 if active else 0, now_iso, now_iso),
            )

    def upsert_subscriber(
        self,
        chat_id: str,
        username: str = "",
        first_name: str = "",
        label: str = "subscriber",
        active: bool = True,
    ) -> None:
        if not chat_id:
            return
        self._upsert_subscriber_sqlite(
            chat_id=str(chat_id),
            username=username,
            first_name=first_name,
            label=label,
            active=active,
        )
        if self.mongo_store is not None:
            self.mongo_store.upsert_subscriber(
                chat_id=str(chat_id),
                username=username,
                first_name=first_name,
                label=label,
                active=active,
            )

    def get_active_subscribers(self) -> list[str]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT chat_id FROM telegram_subscribers WHERE active = 1 ORDER BY subscribed_at ASC"
            ).fetchall()
        return [str(r["chat_id"]) for r in rows if r["chat_id"]]

    @staticmethod
    def _row_to_signal(row: sqlite3.Row) -> Signal:
        return Signal(
            signal_id=row["signal_id"],
            strategy=row["strategy"],
            direction=row["direction"],
            timeframe=row["timeframe"],
            created_at=pd.Timestamp(row["created_at"]),
            entry=float(row["entry"]),
            sl=float(row["sl"]),
            effective_sl=float(row["effective_sl"]),
            tp1=float(row["tp1"]),
            tp2=float(row["tp2"]),
            rr_tp2=float(row["rr_tp2"]),
            score=int(row["score"]),
            risk_pct=float(row["risk_pct"]),
            lots=int(row["lots"]),
            lot_size=int(row["lot_size"]),
            status=SignalStatus(row["status"]),
            entry_touched_at=pd.Timestamp(row["entry_touched_at"]) if row["entry_touched_at"] else None,
            tp1_hit_at=pd.Timestamp(row["tp1_hit_at"]) if row["tp1_hit_at"] else None,
            closed_at=pd.Timestamp(row["closed_at"]) if row["closed_at"] else None,
            close_price=float(row["close_price"]) if row["close_price"] is not None else None,
            realized_r=float(row["realized_r"]) if row["realized_r"] is not None else None,
            pnl_inr=float(row["pnl_inr"]) if row["pnl_inr"] is not None else None,
            reason=row["reason"] or "",
            metadata=json.loads(row["metadata_json"] or "{}"),
        )

    def get_open_signals(self) -> list[Signal]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM signals WHERE status IN ('PENDING', 'ACTIVE', 'TP1_HIT') ORDER BY created_at ASC"
            ).fetchall()
        return [self._row_to_signal(r) for r in rows]

    def list_signals(self, limit: int = 50, trading_date: date | None = None) -> list[Signal]:
        query = "SELECT * FROM signals"
        params: list[Any] = []
        if trading_date is not None:
            query += " WHERE trading_date = ?"
            params.append(trading_date.isoformat())
        query += " ORDER BY created_at DESC LIMIT ?"
        params.append(limit)
        with self._connect() as conn:
            rows = conn.execute(query, params).fetchall()
        return [self._row_to_signal(r) for r in rows]

    def set_meta(self, key: str, value: str) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO engine_meta (key, value) VALUES (?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value
                """,
                (key, value),
            )

    def get_meta(self, key: str) -> str | None:
        with self._connect() as conn:
            row = conn.execute("SELECT value FROM engine_meta WHERE key = ?", (key,)).fetchone()
        return str(row["value"]) if row else None


def create_signal_database(config: "AppConfig") -> SignalDatabase:
    """Create SignalDatabase backed by SQLite and dedicated NIFTY 50 MongoDB collections."""
    mongo_store: MongoSignalStore | None = None
    if config.storage.mongodb_uri:
        mongo_store = MongoSignalStore(
            uri=config.storage.mongodb_uri,
            db_name=config.storage.mongodb_db_name,
            signals_collection=config.storage.nifty_signals_collection,
            trades_collection=config.storage.nifty_trades_collection,
            equity_collection=config.storage.nifty_equity_collection,
            subscribers_collection=config.storage.nifty_subscribers_collection,
        )
        mongo_store.ensure_collections()

    db = SignalDatabase(config.storage.sqlite_path, mongo_store=mongo_store)
    if mongo_store is not None and mongo_store.connected:
        db.sync_from_mongo()
    if config.telegram.chat_id:
        for cid in [c.strip() for c in str(config.telegram.chat_id).split(",") if c.strip()]:
            lbl = "group" if cid.startswith("-") else "primary"
            db.upsert_subscriber(cid, label=lbl, active=True)
    return db
