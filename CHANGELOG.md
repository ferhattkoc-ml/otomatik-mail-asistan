# Değişiklik günlüğü

Sürümleme: [SemVer](https://semver.org/lang/tr/). 1.0 öncesi küçük sürümlerde uyumsuz değişiklik olabilir.

## [0.1.0] - yayımlanmadı

İlk sürüm (yalnız Türkçe).

- Çekirdek hat: ön eleme, hız sınırı, kişisel veri maskeleme, anlama (tek model çağrısı), normalizasyon, katalog sorgusu, şablonlu cevap, doğrulama, gönderim kararı.
- Profil tabanlı sektör desteği (bağlantı elemanları, halı yıkama örnekleri), katalog bağlayıcıları (CSV adresi, REST/JSON, SQLite, dosya, webhook).
- Panel: kuyruk, talepler, katalog güncelleme (doğrulama raporu, geri alma), istatistik, maliyet, bildirimler, ayarlar, gizlilik; çok kullanıcılı (yönetici/operatör), kilit ve atama.
- Model sağlayıcıları: Anthropic, OpenAI, Gemini, Groq, DeepSeek ve OpenAI uyumlu özel adres. Panelde modeller listeden seçilir (hızlı/dengeli/güçlü, fiyatlı); görev başına (maili anlama, cevap üslubu) ayrı model ve düşünme eforu; servisten güncel liste getirilebilir. Claude efor/düşünme ayarı resmi dokümana göre (`output_config.effort`, model başına düşünme kapatma kipi).
- Mail: IMAP/SMTP (TLS) ve Google/Microsoft OAuth; çalıştırıcı ve sağlık ucu.
- Saklama süresi ve gönderici verisi silme; e-posta güvenliği ve veri saklama belgeleri.
- Docker ve compose dosyaları (derlenmedi, bkz. docs/KURULUM.md).
