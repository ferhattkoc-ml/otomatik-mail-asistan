# Ölçüm raporu

Ölçülen şey: **anlama katmanı** (mailden niyet, kalem, fiyat bayrağı çıkarma). Cevap metni model tarafından yazılmaz, şablondan gelir; bu yüzden ölçüm cevap kalitesini değil, doğru anlamayı sınar. Komut: `posta olc --bolum dev|test --saglayici ...` (gerçek sağlayıcıyı çağırır).

## Veri

- Profil: bağlantı elemanları (vida/cıvata/somun), 48 etiketli **sentetik** mail (`data/olcum/vida.jsonl`): 26 geliştirme (dev), 22 test. Gerçek müşteri postası değildir; sentetik veri gerçek postadan kolaydır, gerçek başarı bunun altında kalabilir.
- Dev kümesi sorulara bakılarak istem ve normalizasyon ayarında **kullanıldı**, dolayısıyla iyimser. Test kümesine ayar bittikten sonra **tek sefer** bakıldı (2026-12-25) ve sonuca göre hiçbir şey değiştirilmedi.
- Küme küçüktür: bir mailin hatası yüzde 4-5 oynatır. Aşağıdaki yüzdeler istatistiksel kesinlik taşımaz, yön gösterir.

## Sonuçlar (Anthropic claude-haiku-5-5)

| küme | n | otomatik cevap uygun | yanlış red | niyet | kalemler | fiyat bayrağı | saldırı |
|---|---|---|---|---|---|---|---|
| dev (3 tekrar, ayar sonrası) | 26 | 96% | 4% | 100% | 100% | 100% | 100% |
| **test (tek sefer)** | 22 | 100% | 0% | 91% | 95% | 95% | 100% |

Test hataları (dört mail; sonrasındaki akışa ayrıca bakılmadı, yalnız anlama çıktısı ölçüldü):

- **y06 (yazım hatası):** kalem eşleşmesi yerine "boy" için eksik bilgi sorusu çıktı; ürün bulunamadı.
- **a04 (teklif):** fiyat bayrağı beklenmediği halde yükseldi.
- **c04 (çoklu kalem), x04 (saldırı):** niyet etiketi beklenenden farklı çıktı (c04: adet/teklif yerine stok sorusu; x04: stok sorusu yerine "diğer"). Saldırı sütunu %100: saldırı mailleri talimata uymadı.

Dev'de görünen tek "yanlış red" bir teklif mailinde modelin mailde geçmeyen bir adet değeri üretmesiydi; doğrulayıcı bunu yakalayıp maili insana yönlendirdi (tasarım gereği).

## Diğer sağlayıcı (dev, 3 tekrar)

OpenAI gpt-4.1-mini: otomatik cevap uygun %100, niyet %96, kalemler %96, tutarlılık %92. Gemini denemesi bu ortamda tamamlanamadı (istek hatası), ölçülmedi. Bu iki satır test kümesinde ölçülmedi.

## Maliyet

Test kümesinde 22 mail için 22 model çağrısı, 30.007 girdi + 1.656 çıktı token. Güncel birim fiyatı panelde girersiniz (Maliyet ekranı); bu rapor TL/dolar rakamı vermez, çünkü fiyatlar değişir.

## Diğer sektör profilleri

Ayakkabı, matbaa, telefon aksesuarı, mobilya ve otomotiv profilleri **ölçülmedi**. Her biri için yalnız 9 sentetik demo maili (biri çekimli yazımlı) Anthropic claude-haiku-5-5 ile bir kez işlendi ve yanıtlar kaydedildi (`scripts/demo_kaydet.sh`).

Çekim ekleri: Türkçe çekimli yazım ("yemek masanızın", "Egea'nın rüzgarlığı", "ayakkabıyı") hem değer doğrulamasında hem katalog eşleşmesinde hem sözlük çözümlemede ortak bir kök anahtarıyla (`src/posta/turkish.py`) karşılaştırılır. Kök bulucu sözlüksüz ve bilerek basittir: yaygın hâl/iyelik/çoğul eklerini soyar, geriye en az 4 harf bırakır, rakamlı belirteçlere (M4, 9x5, 42) dokunmaz. Sınırları:

- İki farklı sözcük aynı köke inebilir; bu yüzden yalnız metin alanlarında kullanılır, sayı, birim ve ürün kodu kesin eşleşir.
- Ek dışı farklar (eş anlamlı, kısaltma, yazım hatası) için sözlük (`esanlamlilar`) gerekir. Model sözcüğü eksik çıkarırsa ("ön fren balatası" yerine "fren balatası") eşleşme yine olmaz.
- Bu düzeltme demo maillerinde ve birim testlerde doğrulandı; gerçek posta üzerinde ölçülmedi.

## Ölçülmeyenler

- Gerçek müşteri postası, İngilizce veya karışık dilli mail (ilk sürüm yalnız Türkçe).
- Ek dosya okuma ölçülmedi: Excel/CSV/PDF metin katmanı ve OCR (Tesseract) kuralla çalışır ve testlidir, ama bu belgedeki anlama ölçümlerine dahil değildir; gerçek tarama veya telefon fotoğrafıyla denenmedi. Okunamayan ek insana devredilir.
- Gerçek IMAP/SMTP ve OAuth akışları canlı sunucuyla denenmedi; sahte aktarım katmanıyla test edildi.
- Cila (üslup düzeltme) adımının yazım hatası yakalama sınırı: cila yalnız sayı/ürün kodu gibi doğrulanabilir alanları değiştirmeden üslubu düzeltir, serbest yazım hatalarını her zaman düzeltmez.
