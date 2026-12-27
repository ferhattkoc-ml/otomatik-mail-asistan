"""Hat boyunca kullanılan temel veri modelleri."""

from __future__ import annotations

from pydantic import BaseModel, Field


class Attachment(BaseModel):
    filename: str = ""
    content_type: str = ""
    size: int = 0
    inline: bool = False  # Content-Disposition: inline (ör. imza logosu)
    # Okunabilir ekin (xlsx/csv/pdf, sınırlı boyut) base64 içeriği; yoksa boş. Mail içeriğiyle aynı saklama süresine tabidir (süre dolunca/gönderici
    # silinince email_json ile birlikte gider). Hiçbir API cevabına girmez.
    data: str = Field(default="", repr=False)


class Email(BaseModel):
    """Gelen bir e-posta. Ayrıştırılmış, güvenilmeyen girdi."""

    message_id: str
    sender: str = ""  # yalnızca adres, ör. ali@firma.com
    sender_name: str = ""
    recipients: list[str] = Field(default_factory=list)
    subject: str = ""
    headers: dict[str, str] = Field(default_factory=dict)
    text: str = ""
    html: str = ""
    attachments: list[Attachment] = Field(default_factory=list)

    def header(self, name: str, default: str = "") -> str:
        """Başlık değerini büyük/küçük harf duyarsız döndürür."""
        wanted = name.lower()
        for key, value in self.headers.items():
            if key.lower() == wanted:
                return value
        return default

    def has_header(self, name: str) -> bool:
        wanted = name.lower()
        return any(key.lower() == wanted for key in self.headers)
