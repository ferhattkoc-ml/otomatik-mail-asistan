# Posta Asistan

[![ci](https://github.com/ferhattkoc-ml/otomatik-mail-asistan/actions/workflows/ci.yml/badge.svg)](https://github.com/ferhattkoc-ml/otomatik-mail-asistan/actions/workflows/ci.yml)

Küçük işletmeler için **katalog destekli e-posta cevaplama asistanı**. Gelen maili okur, ne istendiğini çıkarır, **kendi kataloğunuzdan** fiyat ve stok bilgisini bulur, şablonlu bir cevap yazar ve gönderir. Bilgi eksikse müşteriye soru sorar; bilmediği konuda uydurmaz, "çözüm uzmanlarımız iletişime geçecek" der.

Sektörden bağımsızdır: sektör bir **profil dosyasıdır** (`profiles/*.yaml`: alanlar, eşanlamlılar, birimler). Yedi hazır sektör var; `posta profiller` ile listelenir, `--profil <ad>` (Docker'da `POSTA_PROFIL`) ile seçilir:

| Profil | Sektör | Gösterdiği özellik |
|---|---|---|
| `vida` | Bağlantı elemanları | ölçü, birim dönüşümü, stok |
| `hali_yikama` | Halı yıkama | stoksuz hizmet, metrekare, "3x4" ölçü çarpımı |
| `oto_yedek_parca` | Otomotiv yedek parça | araç modeline göre parça (Egea rüzgarlık) |
| `ayakkabi` | Ayakkabı | numara, renk, tür sözlüğü |
| `matbaa` | Matbaa | ürün, boyut, kâğıt; adet başı fiyat |
| `telefon_aksesuar` | Telefon aksesuarı | marka, model, aksesuar türü |
| `mobilya` | Mobilya | genişlik (cm/m dönüşümü), renk |

Her sektörde 8-9 örnek mail ve kayıtlı model yanıtları vardır; `posta demo --profil <ad>` API anahtarı olmadan baştan sona çalışır. Örnek kataloglardaki ürün ve fiyatlar uydurmadır. Anlama başarısı **yalnız vida profilinde ölçüldü** ([docs/OLCUM.md](docs/OLCUM.md)); diğer sektörlerde ölçüm yoktur, demo yanıtları sentetik maillerle bir kez kaydedilmiştir. Kendi sektörünüz için bunlardan birini kopyalayıp düzenleyin.

> Durum: 0.1, ilk sürüm. Yalnız Türkçe. Gerçek posta kutusuyla üretimde denenmedi; ölçümler sentetik veriyledir ([docs/OLCUM.md](docs/OLCUM.md)).

## Nasıl çalışır

Cevap metnini model yazmaz. Model yalnızca maili **anlar** (tek çağrı: niyet, kalemler, değerler); gerisi kural tabanlıdır:

ön eleme (otomatik/toplu mail) → hız sınırı → kişisel veri maskeleme → anlama (model) → normalizasyon (birim, eşanlamlı) → katalog sorgusu → şablonlu cevap → doğrulama → gönderim kararı.

Model çıktısındaki her değer mailde geçmiyorsa reddedilir; fiyat ve stok yalnız katalogdan gelir. Güven düşükse veya bir kontrol başarısızsa mail insana devredilir. Ayrıntı: [docs/DESIGN.md](docs/DESIGN.md).

## Hızlı başlangıç (model anahtarı gerekmez)

```bash
python -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
posta demo          # kayıtlı model yanıtlarıyla örnek mailleri baştan sona işler
pytest -q
```

Panel ve Docker: [docs/KURULUM.md](docs/KURULUM.md).

## Neler var

- Firma bilgileri: "Ne iş yapıyorsunuz, neredesiniz, çalışma saatleriniz?" gibi hazır soruların cevabını panelde bir kez yazarsınız (kendi sorunuzu da ekleyebilirsiniz); müşteri sorunca yazdığınız metin aynen gider. Model cevabı yazmaz, yalnız hangi sorunun sorulduğunu seçer; cevabı yazılmamış soru modele hiç gösterilmez, mail insana düşer.
- Katalog: panelden CSV yükleme (önce doğrulama raporu, sonra onay, tek tıkla geri alma), tek kayıt düzenleme, "güncelleniyor" kipi; zamanlı CSV/REST/SQLite/webhook bağlayıcıları.
- Panel (Next.js): kuyruk, talepler, katalog, istatistik, maliyet, bildirimler, ayarlar, gizlilik. Çok kullanıcılı (yönetici/operatör), talep kilidi ve atama.
- Mail: IMAP/SMTP (yalnız TLS) ve Gmail/Microsoft 365 için OAuth.
- Gizlilik: kişisel veri maskeleme, saklama süresi, gönderici verisini silme ([docs/VERI-SAKLAMA.md](docs/VERI-SAKLAMA.md)).
- Güvenlik ve teslim edilebilirlik: [docs/EPOSTA-GUVENLIGI.md](docs/EPOSTA-GUVENLIGI.md), [SECURITY.md](SECURITY.md).

## Bilmeniz gerekenler (sınırlar)

- **Otomatik gönderim varsayılan olarak açıktır.** Cevaplar, kuralları geçince (3 dakika gecikmeyle, panelden iptal edilebilir) kendiliğinden gider. Kapatmak için `POSTA_OTOMATIK_GONDERIM=0`. Önce kendi adresinize deneyin.
- **Modele giden metin dış sağlayıcıya (Anthropic/OpenAI/Gemini) gider.** Ad, e-posta, telefon, TC, IBAN gibi kişisel veriler önce maskelenir; maskeleme kural tabanlıdır ve serbest metindeki her adı/adresi yakalayamaz. Maskeleme doğrulanamazsa mail modele gönderilmez. **Bu bir KVKK/GDPR uyumluluğu garantisi değildir**; veri sorumlusu işletmedir, hukuki değerlendirmeyi kendi danışmanınızla yapın.
- Ölçümler **sentetik** veriyledir; küçük kümede (48 mail) yön gösterir, kesinlik vermez. Test kümesinde anlama doğruluğu dev kümesinden düşüktür ([docs/OLCUM.md](docs/OLCUM.md)).
- Ek dosyalar (PDF, görsel) okunmaz; ek içeren mail insana devredilir ve müşteriye "ekinizi aldık" cevabı gider.
- Giriş denemesi sınırı istemci adresine bağlıdır; ters vekil arkasında `X-Forwarded-For` desteği henüz yoktur.
- Çok sözcüklü sözlük ifadeleri (ör. "paslanmaz çelik") profilde ayrıca tanımlanmalıdır; yazım hatalı kalıp otomatik tahmin edilmez.
- Sağlayıcıya gönderilen veri ve maliyet sizin hesabınızdan çıkar; günlük bütçe tavanı için `POSTA_GUNLUK_BUTCE`.

## Katkı ve lisans

[ROADMAP.md](ROADMAP.md) · [CONTRIBUTING.md](CONTRIBUTING.md) · [SECURITY.md](SECURITY.md) · [CHANGELOG.md](CHANGELOG.md) · Lisans: kaynağı görülebilir, tüm hakları saklı ([LICENSE](LICENSE)). Kod okunabilir ve incelenebilir; **çalıştırmak, kopyalamak, değiştirmek, entegre etmek ve dağıtmak yazılı izin gerektirir.** Açık kaynak değildir.
