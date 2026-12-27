"""Ek okuma, 2. basamak: yerel OCR (Tesseract). Taranmış PDF ve görsel ekler için. İsteğe bağlıdır; Tesseract yoksa hiçbir şey olmaz,
ek eskisi gibi insana devredilir. Veri bu makineden çıkmaz.

`Engine.recognize(görüntü baytları)` satır listesi döndürür; her satırın metni ve güveni (0-100) vardır. Testler sahte motor verir."""

from __future__ import annotations

import io
import shutil
from dataclasses import dataclass
from typing import Protocol

MIN_LINE_CONFIDENCE = 70.0   # bunun altındaki satır "okunamadı" sayılır
MAX_PIXELS = 25_000_000      # çok büyük görüntü açılmaz


@dataclass(frozen=True)
class Line:
    text: str
    confidence: float


class Engine(Protocol):
    def recognize(self, image: bytes) -> list[Line]: ...


class OcrError(Exception):
    """Görüntü çözülemedi ya da motor hata verdi (ayrıntı yazılmaz)."""


class TesseractEngine:
    def __init__(self) -> None:
        import pytesseract
        self._t = pytesseract
        have = set(pytesseract.get_languages(config=""))
        wanted = [lang for lang in ("tur", "eng") if lang in have]
        if not wanted:
            raise RuntimeError("Tesseract dil verisi yok")
        self.lang = "+".join(wanted)

    def recognize(self, image: bytes) -> list[Line]:
        try:
            from PIL import Image
            Image.MAX_IMAGE_PIXELS = MAX_PIXELS
            img = Image.open(io.BytesIO(image))
            img.load()
            data = self._t.image_to_data(img.convert("L"), lang=self.lang, output_type=self._t.Output.DICT, timeout=30)
        except Exception:  # noqa: BLE001 - bozuk görüntü, zaman aşımı vb.
            raise OcrError("görüntü okunamadı") from None
        lines: dict[tuple[int, int, int], list[tuple[str, float]]] = {}
        for i, word in enumerate(data["text"]):
            conf = float(data["conf"][i])
            if not word.strip() or conf < 0:
                continue
            lines.setdefault((data["block_num"][i], data["par_num"][i], data["line_num"][i]), []).append((word.strip(), conf))
        return [Line("  ".join(w for w, _ in ws), min(c for _, c in ws)) for ws in lines.values()]


def available() -> bool:
    """Tesseract, python paketleri ve dil verisi hazır mı?"""
    if shutil.which("tesseract") is None:
        return False
    try:
        TesseractEngine()
    except Exception:  # noqa: BLE001
        return False
    return True


def default_engine() -> Engine | None:
    return TesseractEngine() if available() else None
