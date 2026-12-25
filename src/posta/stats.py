"""Kalıcı kayıtlar ve istatistik (9.4): model çağrıları, fiyat tablosu, mail sonuçları.

- `SqliteUsageLog`: `UsageLog` ile aynı arayüz, kayıtlar veritabanında. Satırda yalnız token sayıları durur;
  maliyet OKUNURKEN fiyat tablosundan hesaplanır, böylece sonradan girilen fiyat geçmiş çağrılara da uygulanır.
  Fiyatı girilmemiş model "fiyatsız çağrı" sayılır, 0 TL uydurulmaz.
- `PriceTable`: model başına 1 milyon token fiyatı (para birimi etiketi kullanıcıya aittir).
- `OutcomeLog`: her işlenen mailin sonucu (otomatik/taslak/devir...), niyet ve nedenler. Mail metni, gönderen
  adresi veya müşteri adı yazılmaz; yalnız sayılabilir bilgiler.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation

from .db import epoch
from .model_client import CallRecord, Pricing, Totals

_SCHEMA = """
CREATE TABLE IF NOT EXISTS model_call (
    id INTEGER PRIMARY KEY, at INTEGER NOT NULL, layer TEXT NOT NULL, model TEXT NOT NULL,
    input_tokens INTEGER NOT NULL, output_tokens INTEGER NOT NULL, cached_tokens INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS model_call_at ON model_call(at);
CREATE TABLE IF NOT EXISTS model_price (
    model TEXT PRIMARY KEY, input_per_mtok TEXT NOT NULL, output_per_mtok TEXT NOT NULL,
    cached_per_mtok TEXT, currency TEXT NOT NULL DEFAULT 'USD'
);
CREATE TABLE IF NOT EXISTS mail_outcome (
    id INTEGER PRIMARY KEY, at INTEGER NOT NULL, mail_id INTEGER, result TEXT NOT NULL, intent TEXT NOT NULL DEFAULT '',
    stage TEXT NOT NULL DEFAULT '', handoff INTEGER NOT NULL DEFAULT 0, polished INTEGER NOT NULL DEFAULT 0,
    reasons TEXT NOT NULL DEFAULT '[]'
);
CREATE INDEX IF NOT EXISTS mail_outcome_at ON mail_outcome(at);
"""

MAX_REASONS = 5
MAX_REASON_CHARS = 120


def ensure_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(_SCHEMA)


class PriceTable:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn
        ensure_schema(conn)

    def set(self, model: str, input_per_mtok: str, output_per_mtok: str, cached_per_mtok: str | None = None,
            currency: str = "USD") -> None:
        model = model.strip()
        if not model or len(model) > 100:
            raise ValueError("model adı boş veya çok uzun")
        currency = currency.strip().upper()
        if not (1 <= len(currency) <= 5):
            raise ValueError("para birimi 1-5 harf olmalı")
        values = []
        for label, raw in (("girdi", input_per_mtok), ("çıktı", output_per_mtok), ("önbellek", cached_per_mtok)):
            if raw is None or raw == "":
                values.append(None)
                continue
            try:
                value = Decimal(raw.strip().replace(",", "."))
            except InvalidOperation as exc:
                raise ValueError(f"{label} fiyatı sayı değil") from exc
            if value < 0 or not value.is_finite() or value > Decimal(100000):
                raise ValueError(f"{label} fiyatı 0 ile 100000 arasında olmalı")
            values.append(str(value))
        if values[0] is None or values[1] is None:
            raise ValueError("girdi ve çıktı fiyatı zorunlu")
        self.conn.execute(
            "INSERT INTO model_price(model, input_per_mtok, output_per_mtok, cached_per_mtok, currency) VALUES (?,?,?,?,?) "
            "ON CONFLICT(model) DO UPDATE SET input_per_mtok=excluded.input_per_mtok, output_per_mtok=excluded.output_per_mtok, "
            "cached_per_mtok=excluded.cached_per_mtok, currency=excluded.currency",
            (model, values[0], values[1], values[2], currency))

    def remove(self, model: str) -> bool:
        return bool(self.conn.execute("DELETE FROM model_price WHERE model=?", (model,)).rowcount)

    def all(self) -> dict[str, tuple[Pricing, str]]:
        """Yöneticinin girdiği fiyatlar; girilmeyen modeller için resmî sayfalardan derlenen katalog fiyatı (USD)."""
        from .model_catalog import catalog_prices  # noqa: PLC0415

        out = {m: (Pricing(i, o, None), "USD") for m, (i, o) in catalog_prices().items()}
        out.update(self.manual())
        return out

    def manual(self) -> dict[str, tuple[Pricing, str]]:
        """Yalnız yöneticinin elle girdiği fiyatlar."""
        out = {}
        for r in self.conn.execute("SELECT * FROM model_price ORDER BY model"):
            out[r["model"]] = (Pricing(Decimal(r["input_per_mtok"]), Decimal(r["output_per_mtok"]),
                                       Decimal(r["cached_per_mtok"]) if r["cached_per_mtok"] is not None else None),
                               r["currency"])
        return out


def _cost(p: Pricing, fresh: int, cached: int, output: int) -> Decimal:
    cached_rate = p.input_per_mtok if p.cached_input_per_mtok is None else p.cached_input_per_mtok
    return (Decimal(fresh) * p.input_per_mtok + Decimal(cached) * cached_rate + Decimal(output) * p.output_per_mtok) / Decimal(1_000_000)


class SqliteUsageLog:
    """`UsageLog` ile aynı arayüz (add, records, totals, by_layer), kalıcı."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn
        self.prices = PriceTable(conn)
        self._lock = threading.Lock()

    def add(self, record: CallRecord) -> None:
        cached = min(record.cached_input_tokens, record.input_tokens)
        at = record.at if record.at.tzinfo else record.at.astimezone()  # saat dilimsiz sayaç yerel saat sayılır
        with self._lock:
            self.conn.execute(
                "INSERT INTO model_call(at, layer, model, input_tokens, output_tokens, cached_tokens) VALUES (?,?,?,?,?,?)",
                (epoch(at), record.layer, record.model, record.input_tokens, record.output_tokens, cached))

    @property
    def records(self) -> list[CallRecord]:
        prices = self.prices.all()
        out = []
        for r in self.conn.execute("SELECT * FROM model_call ORDER BY id"):
            p = prices.get(r["model"])
            cost = _cost(p[0], r["input_tokens"] - r["cached_tokens"], r["cached_tokens"], r["output_tokens"]) if p else None
            out.append(CallRecord(datetime.fromtimestamp(r["at"]).astimezone(), r["layer"], r["model"], r["input_tokens"],
                                  r["output_tokens"], r["cached_tokens"], cost))
        return out

    def _groups(self, where: str, params: tuple, group: str) -> list[sqlite3.Row]:
        return self.conn.execute(
            f"SELECT {group} AS grp, model, COUNT(*) calls, SUM(input_tokens) i, SUM(output_tokens) o, SUM(cached_tokens) c "
            f"FROM model_call WHERE {where} GROUP BY grp, model", params).fetchall()

    def _totals_from(self, rows: list[sqlite3.Row]) -> Totals:
        prices = self.prices.all()
        calls = i = o = unpriced = 0
        cost = Decimal(0)
        for r in rows:
            calls += r["calls"]; i += r["i"]; o += r["o"]
            p = prices.get(r["model"])
            if p is None:
                unpriced += r["calls"]
            else:
                cost += _cost(p[0], r["i"] - r["c"], r["c"], r["o"])
        return Totals(calls, i, o, cost, unpriced)

    def totals(self, *, layer: str | None = None, day: date | None = None, since: datetime | None = None) -> Totals:
        where, params = "1=1", []
        if layer is not None:
            where += " AND layer=?"; params.append(layer)
        if day is not None:
            start = datetime(day.year, day.month, day.day, tzinfo=since.tzinfo if since else None).astimezone()
            where += " AND at>=? AND at<?"
            params += [int(start.timestamp()), int((start + timedelta(days=1)).timestamp())]
        if since is not None:
            where += " AND at>=?"; params.append(epoch(since))
        return self._totals_from(self._groups(where, tuple(params), "1"))

    def by_layer(self) -> dict[str, Totals]:
        layers = [r[0] for r in self.conn.execute("SELECT DISTINCT layer FROM model_call ORDER BY layer")]
        return {layer: self.totals(layer=layer) for layer in layers}

    # --- panel için kırılımlar ----------------------------------------------

    def breakdown(self, since: datetime, by: str) -> dict[str, Totals]:
        """`by`: layer | model | day. Dönem başından beri."""
        col = {"layer": "layer", "model": "model", "day": "date(at, 'unixepoch')"}[by]
        rows = self._groups("at>=?", (epoch(since),), col)
        grouped: dict[str, list[sqlite3.Row]] = {}
        for r in rows:
            grouped.setdefault(str(r["grp"]), []).append(r)
        return {k: self._totals_from(v) for k, v in sorted(grouped.items())}


@dataclass(frozen=True)
class OutcomeRow:
    at: int
    result: str
    intent: str
    stage: str
    handoff: bool
    polished: bool
    reasons: list[str]


class OutcomeLog:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn
        ensure_schema(conn)

    def add(self, now: datetime, *, result: str, mail_id: int | None = None, intent: str = "", stage: str = "",
            handoff: bool = False, polished: bool = False, reasons: list[str] | None = None) -> None:
        trimmed = [r[:MAX_REASON_CHARS] for r in (reasons or [])[:MAX_REASONS]]
        self.conn.execute(
            "INSERT INTO mail_outcome(at, mail_id, result, intent, stage, handoff, polished, reasons) VALUES (?,?,?,?,?,?,?,?)",
            (epoch(now), mail_id, result, intent, stage, int(handoff), int(polished), json.dumps(trimmed, ensure_ascii=False)))

    def summary(self, since: datetime) -> dict[str, object]:
        t = epoch(since)
        q = self.conn.execute
        total = q("SELECT COUNT(*) FROM mail_outcome WHERE at>=?", (t,)).fetchone()[0]

        def counts(col: str) -> dict[str, int]:
            return {r[0] or "-": r[1] for r in q(
                f"SELECT {col}, COUNT(*) FROM mail_outcome WHERE at>=? GROUP BY {col} ORDER BY COUNT(*) DESC", (t,))}

        reasons: dict[str, int] = {}
        for (raw,) in q("SELECT reasons FROM mail_outcome WHERE at>=?", (t,)):
            for reason in json.loads(raw):
                reasons[reason] = reasons.get(reason, 0) + 1
        return {
            "total": total,
            "by_result": counts("result"),
            "by_intent": counts("intent"),
            "handoff": q("SELECT COUNT(*) FROM mail_outcome WHERE at>=? AND handoff=1", (t,)).fetchone()[0],
            "polished": q("SELECT COUNT(*) FROM mail_outcome WHERE at>=? AND polished=1", (t,)).fetchone()[0],
            "daily": {r[0]: r[1] for r in q(
                "SELECT date(at,'unixepoch'), COUNT(*) FROM mail_outcome WHERE at>=? GROUP BY 1 ORDER BY 1", (t,))},
            "top_reasons": sorted(({"reason": k, "count": v} for k, v in reasons.items()), key=lambda x: -x["count"])[:10],
        }
