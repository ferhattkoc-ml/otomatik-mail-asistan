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
TARGET_WIDTH = 1600          # daha dar görüntü büyütülür
MAX_SKEW = 10                # derece; bundan fazla eğri sayfa düzeltilmez


@dataclass(frozen=True)
class Line:
    text: str
    confidence: float


class Engine(Protocol):
    def recognize(self, image: bytes) -> list[Line]: ...


class OcrError(Exception):
    """Görüntü çözülemedi ya da motor hata verdi (ayrıntı yazılmaz)."""


def _row_score(img) -> float:
    """Satır satır ortalama parlaklığın değişintisi: yazı satırları yatay hizalıysa en yüksektir."""
    from PIL import Image
    col = img.convert("L").resize((1, img.height), Image.BOX).tobytes()
    mean = sum(col) / len(col)
    return sum((v - mean) ** 2 for v in col)


def _deskew(img):
    from PIL import Image
    small = img.copy()
    small.thumbnail((600, 600))
    best, best_angle = -1.0, 0.0
    for step in range(-MAX_SKEW * 2, MAX_SKEW * 2 + 1):   # yarım derecelik adımlar
        angle = step / 2
        score = _row_score(small.rotate(angle, resample=Image.BILINEAR, fillcolor=255))
        if score > best:
            best, best_angle = score, angle
    return img if best_angle == 0 else img.rotate(best_angle, resample=Image.BICUBIC, expand=True, fillcolor=255)


def prepare(img):
    """Tesseract için ön işlem: gri, kontrast, eğriliği düzeltme, küçük görüntüyü büyütme. İçeriği değiştirmez, yalnız okunabilirliği artırır."""
    from PIL import Image, ImageFilter, ImageOps
    img = ImageOps.autocontrast(img.convert("L"))
    if img.width < TARGET_WIDTH:
        scale = TARGET_WIDTH / img.width
        img = img.resize((TARGET_WIDTH, max(1, round(img.height * scale))), Image.LANCZOS)
    img = img.filter(ImageFilter.MedianFilter(3))           # tuz-biber gürültüsü
    return _deskew(img)


def open_upright(image: bytes):
    """Görüntüyü açar ve EXIF yönünü uygular: telefon fotoğrafları çoğu kez yan yatık saklanır, yönü yalnız etiketle belirtir
    (Orientation=6 vb.). Uygulanmazsa yazı 90° dönük kalır ve OCR hiçbir şey okuyamaz."""
    from PIL import Image, ImageOps
    Image.MAX_IMAGE_PIXELS = MAX_PIXELS
    img = Image.open(io.BytesIO(image))
    img.load()
    return ImageOps.exif_transpose(img)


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
            img = open_upright(image)
            data = self._t.image_to_data(prepare(img), lang=self.lang, output_type=self._t.Output.DICT, timeout=30)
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
