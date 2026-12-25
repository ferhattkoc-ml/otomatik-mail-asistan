"""Model istemcisi arayüzü, maliyet kaydı ve kayıtlı yanıt oynatma.

Çekirdek bir model sağlayıcısını tanımaz; yalnız `ModelClient` arayüzünü bilir. Gerçek
sağlayıcı bağlayıcıları (Claude, OpenAI, Gemini) ayrı adımlarda bu arayüzü uygular.

Katmanlar, istemciyi üst üste sarar:

    MeteredClient      her çağrıyı kaydeder, günlük bütçe tavanını uygular
      RecordingClient  (isteğe bağlı) yanıtları dosyaya yazar
        gerçek istemci

Testler ve demo `ReplayClient` ile çalışır: ağa çıkmaz, anahtar ve maliyet gerektirmez.

Gizlilik: modele giden metin zaten maskelenmiştir (bkz. `masking`). Kayıt dosyası yine de
istek metnini saklamaz, yalnız özetini (hash) saklar.
"""

from __future__ import annotations

import hashlib
import json
import threading
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Callable, Mapping, Protocol


@dataclass(frozen=True)
class ModelRequest:
    layer: str  # "anlama", "cila" ... maliyetin hangi katmana yazılacağı
    system: str
    user: str
    max_output_tokens: int = 512


@dataclass(frozen=True)
class ModelResponse:
    text: str
    model: str
    input_tokens: int
    output_tokens: int
    cached_input_tokens: int = 0  # input_tokens'ın içinde; indirimli fiyatlanır


class ModelClient(Protocol):
    """Çekirdeğin modelden beklediği her şey."""

    def complete(self, request: ModelRequest) -> ModelResponse: ...


class BudgetExceeded(Exception):
    """Günlük bütçe tavanı doldu. Çağıran mail devir moduna geçer."""


class ReplayMiss(Exception):
    """Kayıt dosyasında bu istek için yanıt yok."""


# ---------------------------------------------------------------------------
# Fiyat ve maliyet
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Pricing:
    """Bir modelin fiyatı, 1 milyon token başına (para birimi kullanıcıya aittir)."""

    input_per_mtok: Decimal
    output_per_mtok: Decimal
    cached_input_per_mtok: Decimal | None = None  # None ise önbellek indirimi yok

    def cost(self, response: ModelResponse) -> Decimal:
        cached = min(response.cached_input_tokens, response.input_tokens)
        cached_rate = self.input_per_mtok if self.cached_input_per_mtok is None else self.cached_input_per_mtok
        fresh = response.input_tokens - cached
        total = (
            Decimal(fresh) * self.input_per_mtok
            + Decimal(cached) * cached_rate
            + Decimal(response.output_tokens) * self.output_per_mtok
        )
        return total / Decimal(1_000_000)


@dataclass(frozen=True)
class CallRecord:
    at: datetime
    layer: str
    model: str
    input_tokens: int
    output_tokens: int
    cached_input_tokens: int
    cost: Decimal | None  # None: modelin fiyatı tanımlı değil, uydurma 0 yazılmaz


@dataclass(frozen=True)
class Totals:
    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cost: Decimal = Decimal(0)
    unpriced_calls: int = 0  # fiyatı bilinmediği için maliyete katılmayan çağrılar


class UsageLog:
    """Çağrı kaydı. Panelin Maliyet ekranı ve ölçüm raporu bunu okur."""

    def __init__(self) -> None:
        self._records: list[CallRecord] = []
        self._lock = threading.Lock()

    def add(self, record: CallRecord) -> None:
        with self._lock:
            self._records.append(record)

    @property
    def records(self) -> list[CallRecord]:
        with self._lock:
            return list(self._records)

    def totals(self, *, layer: str | None = None, day: date | None = None) -> Totals:
        rows = [
            r
            for r in self.records
            if (layer is None or r.layer == layer) and (day is None or r.at.date() == day)
        ]
        return Totals(
            calls=len(rows),
            input_tokens=sum(r.input_tokens for r in rows),
            output_tokens=sum(r.output_tokens for r in rows),
            cost=sum((r.cost for r in rows if r.cost is not None), Decimal(0)),
            unpriced_calls=sum(1 for r in rows if r.cost is None),
        )

    def by_layer(self) -> dict[str, Totals]:
        layers = sorted({r.layer for r in self.records})
        return {layer: self.totals(layer=layer) for layer in layers}


class MeteredClient:
    """Her çağrıyı `UsageLog`'a yazar; günlük bütçe doluysa çağrıyı hiç yapmaz."""

    def __init__(
        self,
        inner: ModelClient,
        log: UsageLog,
        pricing: Mapping[str, Pricing],
        *,
        daily_budget: Decimal | None = None,
        clock: Callable[[], datetime] = datetime.now,
    ) -> None:
        self._inner = inner
        self._log = log
        self._pricing = dict(pricing)
        self._daily_budget = daily_budget
        self._clock = clock

    def complete(self, request: ModelRequest) -> ModelResponse:
        now = self._clock()
        if self._daily_budget is not None:
            spent = self._log.totals(day=now.date()).cost
            if spent >= self._daily_budget:
                raise BudgetExceeded(f"günlük bütçe doldu ({spent} / {self._daily_budget})")
        response = self._inner.complete(request)
        pricing = self._pricing.get(response.model)
        self._log.add(
            CallRecord(
                at=now,
                layer=request.layer,
                model=response.model,
                input_tokens=response.input_tokens,
                output_tokens=response.output_tokens,
                cached_input_tokens=response.cached_input_tokens,
                cost=pricing.cost(response) if pricing else None,
            )
        )
        return response


# ---------------------------------------------------------------------------
# Kayıt ve oynatma
# ---------------------------------------------------------------------------


def request_key(request: ModelRequest) -> str:
    """İstek özeti. Katman, sistem talimatı ve kullanıcı metni aynıysa anahtar aynıdır."""
    payload = json.dumps(
        [request.layer, request.system, request.user], ensure_ascii=False, separators=(",", ":")
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _encode(key: str, layer: str, response: ModelResponse) -> str:
    return json.dumps(
        {
            "key": key,
            "layer": layer,
            "model": response.model,
            "text": response.text,
            "input_tokens": response.input_tokens,
            "output_tokens": response.output_tokens,
            "cached_input_tokens": response.cached_input_tokens,
        },
        ensure_ascii=False,
    )


class RecordingClient:
    """Gerçek istemciyi sarar, her yanıtı JSONL dosyasına ekler (istek metni yazılmaz)."""

    def __init__(self, inner: ModelClient, path: Path) -> None:
        self._inner = inner
        self._path = Path(path)
        self._lock = threading.Lock()

    def complete(self, request: ModelRequest) -> ModelResponse:
        response = self._inner.complete(request)
        line = _encode(request_key(request), request.layer, response)
        with self._lock:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            with self._path.open("a", encoding="utf-8") as fh:
                fh.write(line + "\n")
        return response


@dataclass
class ReplayClient:
    """Kayıt dosyasındaki yanıtları oynatır. Kayıtta olmayan istek `ReplayMiss` fırlatır;
    sessizce uydurma yanıt dönmez."""

    _entries: dict[str, ModelResponse] = field(default_factory=dict)

    @classmethod
    def from_file(cls, path: Path) -> "ReplayClient":
        entries: dict[str, ModelResponse] = {}
        for n, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), 1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
                entries[row["key"]] = ModelResponse(
                    text=row["text"],
                    model=row["model"],
                    input_tokens=int(row["input_tokens"]),
                    output_tokens=int(row["output_tokens"]),
                    cached_input_tokens=int(row.get("cached_input_tokens", 0)),
                )
            except (ValueError, KeyError, TypeError) as exc:
                raise ValueError(f"{path}: {n}. satır geçersiz kayıt ({exc})") from exc
        return cls(entries)

    def add(self, request: ModelRequest, response: ModelResponse) -> None:
        """Dosyasız kullanım (testler): isteğe karşılık yanıtı kaydeder."""
        self._entries[request_key(request)] = response

    def complete(self, request: ModelRequest) -> ModelResponse:
        try:
            return self._entries[request_key(request)]
        except KeyError:
            raise ReplayMiss(f"kayıtta yok: katman={request.layer!r}, anahtar={request_key(request)[:12]}") from None
