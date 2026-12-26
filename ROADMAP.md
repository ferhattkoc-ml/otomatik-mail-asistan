# Yol haritası

Bu belge sırayı ve her adımın ne zaman "bitti" sayılacağını söyler. Tarih vermez; sıra, bir öncekinin kapanmasına bağlıdır. Mevcut durum için [CHANGELOG.md](CHANGELOG.md), tasarım gerekçeleri için [docs/DESIGN.md](docs/DESIGN.md) ve [docs/PLAN.md](docs/PLAN.md).

## Değişmeyen ilkeler

Her adım bunlara uymak zorundadır; uymayan özellik eklenmez.

1. **Uydurma yok.** Fiyat, stok ve süre yalnız katalogdan gelir. Bilinmiyorsa soru sorulur veya insana devredilir.
2. **Cevap metnini model yazmaz.** Model niyet ve kalemi çıkarır; cevap şablonla yazılır ve doğrulanır.
3. **Model son çaredir.** Bir iş kuralla, SQL ile veya eşleştirmeyle yapılabiliyorsa modele gitmez. Modele gidecek her yeni özellik isteğe bağlı olur, kapalı gelir.
4. **Ölçülmeyen iddia yazılmaz.** Başarı oranı yalnız ölçüldüğü sektör için söylenir ([docs/OLCUM.md](docs/OLCUM.md)).
5. **Güvenli varsayılan.** Dış sisteme bağlanan her özellik yalnız okur, adres ve zaman aşımı denetler, sır panelde şifreli durur, sohbete ve loga yazılmaz.
6. **Küçük adım.** Her adım: test, yeşil CI, CHANGELOG satırı, belge, ayrı commit.

## Aşama 0: İlk sürüm (v0.1)

Amaç: depo, kendini ilk kez gören biri için anlaşılır ve dürüst olsun.

- [ ] README yeniden yazılır: ne olduğu ilk ekranda, ekran görüntüleri, 60 saniyelik demo, mimari şeması, sınırlar. (Mevcut sürümde neyin zayıf olduğu bakımcıdan öğrenilecek.)
- [ ] `docs/PROFIL.md`: yeni sektör profili yazma rehberi, `posta profil-kontrol <dosya>` komutu (alan, birim ve sözlük hatalarını gösterir).
- [ ] `docker compose up` sıfırdan denenir, `docs/KURULUM.md` buna göre düzeltilir.
- [ ] Gerçek posta kutusu denemesinin bulguları belgelenir (ne çalıştı, ne devredildi).
- [ ] Yeni sektörlerin (ayakkabı, matbaa, telefon aksesuarı, mobilya, otomotiv) anlama ölçümü yapılır ya da README'de "ölçülmedi" kalır.
- [ ] Sürüm etiketi `v0.1.0`.

**Bitti:** temiz bir makinede README'deki komutlarla demo çalışır; CI yeşil; sınırlar bölümü gerçek durumu söyler.

## Aşama 1: Stok ve ürün bağlantısı (v0.2)

Amaç: ürün ve stok, firmanın kendi programından otomatik gelsin; elle CSV yüklemek zorunlu olmasın.

Bugün zaten var: CSV adresi, REST/JSON, SQLite, dosya ve webhook bağlayıcıları (`catalog_sync.py`, `catalog_source.py`), zamanlama, doğrulama raporu, geri alma. Bu aşama onların üstüne kurulur, yeniden yazmaz.

**1a. Takılabilir bağlayıcı sözleşmesi**
- Küçük sözleşme: `ürünleri ver` ve `stok ver`. Sunucudaki `connectors/` klasöründen yüklenir.
- Panelden kod yükleme yoktur (güvenlik). Kendi koduyla bağlayan, sunucuya koyar.
- Örnek: sahte bir stok programı, sözleşme testi, "Kendi bağlayıcını yaz" rehberi.

**1b. Panelden veritabanı bağlantısı** (Katalog sayfasında "Bağlantılar")
- İlk sürüm PostgreSQL ve MySQL; SQL Server isteğe bağlı ek paket.
- Bağlantı bilgisi şifreli; bağlantıyı dene; tablo veya sorgu seç, 10 satır önizleme.
- Sütun eşleme: sütun adlarından tahmin, kullanıcı düzeltir.
- Zamanlama 1-5 dakika; değişiklik gelince önce inceleme.
- Yalnız SELECT; adres/SSRF denetimi; zaman aşımı; satır sınırı.

**1c. Stok tazeliği**
- Her senkronun saati tutulur. Eşik süreden eskiyse asistan stok sayısı söylemez, "teyit edip döneceğiz" der ve görüşme panele düşer.
- Stok gösterimi firma ayarı: kesin sayı, bant (var / az / yok; varsayılan) veya söyleme.
- "Satılabilir stok" sütununu firma işaretler (eldeki stok ile satılabilir stok farklıdır).

**1d. Hazır program şablonları**
- Logo, Mikro, Netsis gibi programlar için şablon, ancak gerçek şemayla doğrulanarak. Doğrulanmamış şablon yayımlanmaz; topluluk katkısıyla büyür.
- Cevap anında canlı sorgu bu aşamada yok; ilk sürüm senkron tabanlıdır.

**Bitti:** örnek veritabanından ürün ve stok panelden bağlanıp çekilir; stok eskiyince asistan sayı söylemez (testli); bağlayıcı yazma rehberi sıfırdan izlenip çalışır.

## Aşama 2: Ölçüm ve güven

Amaç: sistemin ne kadar işe yaradığı, kullanıcıya ve bakımcıya görünür olsun.

- Panelde ölçüm ekranı: otomatik giden, taslak, devredilen oranı; devir nedenleri; en çok devredilen konular.
- Haftalık özet (panelde ve isteğe bağlı mail).
- Devredilenlerden öğrenme: sık devredilen bir soru için "firma bilgisi cevabı yaz" önerisi (kuralla, modelsiz).
- Cila katmanına "yeni iddia ekleme" kuralı; demo kayıtları yeniden alınır.

**Bitti:** bir haftalık kayıttan ölçüm ekranı doğru sayıları gösterir (testli); rakamlar arayüzde başarı iddiası olarak sunulmaz, yalnız sayım olarak.

## Aşama 3: Müşteri hafızası

Amaç: aynı müşteri ikinci kez yazınca baştan anlatmak zorunda kalmasın.

- Gönderici bazında geçmiş: önceki sorular, ilgilendiği ürünler, verilen cevaplar.
- Kural tabanlı; model hafızası yok. Saklama süresi ve silme mevcut gizlilik ayarlarına bağlı ([docs/VERI-SAKLAMA.md](docs/VERI-SAKLAMA.md)).
- Panelde görüşme ekranında "bu müşteri daha önce" bölümü.

**Bitti:** tekrar yazan müşteride önceki talep panelde görünür; silme isteği hafızayı da siler (testli).

## Aşama 4: Ek okuma

Amaç: Excel, PDF ve görsel ekli mailler insana düşmesin.

- Excel/CSV ek: tablo kuralla okunur, kalemler çıkarılır (modelsiz).
- PDF: metin katmanı varsa kuralla okunur. Taranmış PDF ve fotoğraf için model kullanımı **isteğe bağlı ve kapalı** gelir; açılırsa hangi verinin dışarı gittiği ayarda açıkça yazılır.
- Okunamayan ek yine insana devredilir, mevcut davranış korunur.

**Bitti:** örnek Excel siparişi kalemlere ayrılır ve cevaplanır; model kapalıyken taranmış PDF güvenle devredilir (testli).

## Aşama 5: Teklif ve sipariş akışı

- Toplam tutar kodla hesaplanır (adet x birim fiyat, KDV durumu); model hesap yapmaz.
- Teklif taslağı panelde hazırlanır; müşteriye giden teklif metni şablonla yazılır. Gönderim varsayılan olarak onaylıdır.
- Talep kartı durumları: yeni, teklif verildi, kapandı.

**Bitti:** bir talepten teklif taslağı çıkar, rakamlar doğrulanır, insan onayıyla gider.

## Aşama 6: Müşteriye özel fiyat

- Müşteri veya müşteri grubu bazında iskonto ve özel fiyat listesi, firma tarafından panelde tanımlanır.
- Asistan yalnız tanımlı fiyatı söyler; pazarlık yapmaz, indirim sözü vermez.
- Gönderen doğrulaması ([docs/EPOSTA-GUVENLIGI.md](docs/EPOSTA-GUVENLIGI.md)) başarısızsa özel fiyat gösterilmez.

**Bitti:** tanımlı müşteriye özel fiyat gider, tanımsız ve doğrulanamayan göndericiye liste fiyatı gider (testli).

## Aşama 7: Başka kanallar

- Web formu ve WhatsApp, aynı çekirdeği kullanan ek `MailSource` benzeri kaynaklar olarak.
- Çekirdek kanal bilmez; kanal ayrıntısı bağlayıcıda kalır ([docs/PLAN.md](docs/PLAN.md) ilke 9-10).
- WhatsApp için resmi iş API'si koşulları ve maliyeti aşama başında araştırılır; çalışmayan bir yol kurulmaz.

## Sürekli işler

- Sektör profili eklemek: yeni dosya, örnek katalog, demo kaydı, test.
- Güvenlik: bağımlılık güncellemeleri, `SECURITY.md` bildirimleri.
- Profillerin anlama ölçümü, yeni sektör ekledikçe.
- Bilinen sınırların ([README](README.md)) birer birer kapatılması: ters vekil arkasında `X-Forwarded-For`, çok sözcüklü sözlük ifadeleri.

## Yapmayacaklarımız

- Cevap metnini serbestçe model yazdırmak.
- Fiyat veya stok tahmini.
- Panelden sunucuda çalışacak kod yüklemek.
- Başarı oranını, ölçmediğimiz sektör için söylemek.
- Dış sisteme yazmak (stok düşmek, sipariş açmak). Bağlayıcılar yalnız okur.
- Bakımcının onayı olmadan veriyi dış servise göndermek.

## Açık sorular

- Hangi stok programlarının şeması önce şablon olacak? Gerçek bir şemaya erişim olmadan yazılmaz.
- Müşteri hafızası ve özel fiyat, veri saklama belgesinde hangi süreyle anılacak?
- Aşama 4'te taranmış belge okumak için hangi sağlayıcı ve hangi veri sınırı kabul edilebilir?
