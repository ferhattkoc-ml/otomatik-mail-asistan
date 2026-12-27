# Değişiklik günlüğü

Sürümleme: [SemVer](https://semver.org/lang/tr/). 1.0 öncesi küçük sürümlerde uyumsuz değişiklik olabilir.

## [0.1.0] - yayımlanmadı

- Haftalık özet sayfası: düz metin yerine sayı kartları (önceki haftayla fark), giden cevaplar ve size en çok kalan konular tabloları; "Özeti indir (Excel)" ile CSV dosyası olarak indirilir.
- Etkinlik geçmişi: kod tabanındaki adlar (`outbox:12`, `admin`, `true`, `draft/pending`, `rol #3` gibi) ekranda Türkçe gösterilir; eksik olay adları (rol, toplu düzenleme, davet, parola kodu) eklendi; ayrıntı sütununda hedef ve değişiklik birlikte görünür.
- Özel roller: yönetici kendi rolünü adlandırıp (örn. "Stok sorumlusu") on iki alandan her biri için Yok / Görüntüle / Düzenle izni verebilir; kullanıcıya rol atanır. Kullanıcılar sayfasına "Roller ve yetkiler" sekmesi, rol kartları ve izin düzenleyici yan paneli eklendi. İzinler yalnız menüde değil API'de zorlanır (eşlemesi olmayan uç özel rol için kapalıdır); kullanıcı ve rol yönetimi hiçbir özel role verilemez; rol değişikliği açık oturumda hemen geçerli olur; atanmış kullanıcısı olan rol silinemez. Yerleşik Yönetici ve Operatör davranışı değişmedi.
- Firma bilgileri: "Kendi sorularınız (isteğe bağlı)" ayrı bölümü; sayfanın altına gömülü düğme yerine yeni soru alanı, tek tıkla eklenen örnek sorular (numune, minimum sipariş, garanti vb.), yeni sorunun cevap alanına otomatik odak ve sabit Kaydet çubuğu.
- Katalog sayfası: adlı sütunlar, sıralama, süzgeçler, TL biçimi, CSV dışa aktarma; satıra tıklayınca ürün ayrıntı paneli (hızlı stok/fiyat düzenleme); seçili ürünlerde toplu fiyat (yüzde ya da sabit) ve stok (ayarla ya da ekle) düzenleme — önizlemeli, tek katalog sürümü, hepsi ya da hiçbiri; panelde "az kaldı" işareti için ayarlanabilir eşik (asistanın cevabını değiştirmez).
- Mailde yazılı katalog kodu (V-0316, V0316, v 0316) model çağrılmadan katalogdan bulunur; özellik/fiyat/stok katalogdan gelir, adet yalnız koda bitişik "N adet" kalıbından okunur, belirsizse taslağa düşer. Şikayet/iade sözcükleri, çok uzun mail ve katalogda olmayan kodlarda eski (model) yol kullanılır.
- Gönderen doğrulanamadığında neden artık "gönderen doğrulanamadı" olarak yazılır (önceden yanlışlıkla "gönderen hız sınırı" görünüyordu).
- Panel görünümü giriş ekranıyla aynı dile getirildi: yumuşak köşeler ve sakin gölge, etkin sayfada sol çizgi, kullanıcı kartı ve açık/koyu tema düğmesi yan panelin altında (üstteki kullanıcı şeridi kalktı), menü 900 piksel yükseklikte kaydırmadan sığar. Bugün sayfasında bekleyen işler alarm kırmızısı yerine vurgu rengiyle gösterilir (kırmızı yalnız gönderilemeyen cevap için). Tablolarda boş değerler tek tire yerine silik "—", durum etiketleri satır metniyle hizalı, Ayarlar kartlarında düğmeler aynı hizada.
- E-posta kodu (giriş): kullanıcıya e-posta adresi verilebilir (Kullanıcılar sayfası, `posta yonetici --eposta`); girişte kullanıcı adı yerine geçer. Panelde posta kutusu bağlıysa giriş sayfasında "Parolamı unuttum" e-postaya 6 haneli kod gönderir (15 dakika, tek kullanım, 5 yanlış denemede iptal, saatte en çok 3 kod; kod yalnız Argon2id özetiyle saklanır; adres kayıtlı olsun olmasın aynı cevap verilir). Yeni kullanıcıya adres yazılırsa geçici parola yerine aynı kodla davet gider. Posta kutusu bağlı değilse eski yol (yönetici sıfırlaması, `posta yonetici --sifirla`) geçerlidir. Herkese açık kayıt yoktur. Giden mail, panelde bağlı posta kutusunun SMTP hesabından çıkar. `GET /api/login/options`, `POST /api/password/forgot`, `POST /api/password/reset`.
- Giriş sayfası yeniden tasarlandı: tanıtım alanı ve örnek ekran, açık/koyu tema, kullanıcı adını hatırlama, parola göster/gizle, Caps Lock uyarısı, saate göre selamlama.
- Web formu kanalı (Aşama 7): sitedeki iletişim formundan gelen mesaj mail gibi aynı hattan geçer (`POST /api/public/web-form`, Ayarlar > Web formu). Varsayılan kapalı, yalnız izinli sitelerden kabul; form cevapları her zaman taslak; hız sınırı ve gizli tuzak alanı var.
- Sipariş onayı ve teklif geçerlilik süresi (Aşama 5 tamam): teklif verilmiş talepte müşteri kısa ve açık onay yazarsa kart "sipariş onaylandı" olur ve teşekkür cevabı taslak olarak insana düşer (kural tabanlı, model yok). Geçerlilik süresi Ayarlar > Teklif'ten 1-90 gün ayarlanır (`GET/PUT /api/quote-settings`).
- Müşteriye özel fiyat (Aşama 6): panelde "Müşteri fiyatları" (yalnız yönetici) ile müşteri/alan adı bazında iskonto ve ürüne özel fiyat; yalnız gönderen doğrulaması (SPF/DKIM/DMARC) geçerse uygulanır, aksi halde liste fiyatı gider. Ücretsiz posta alanları alan adıyla tanımlanamaz. Cevap, talep kartı ve teklif aynı fiyatı kullanır.
- Onay bekleyen taslakların metni Giden mailler sayfasından düzenlenebilir (`PUT /api/outbox/{id}/body`): yalnız onaydan önce, boş olamaz, en çok 20.000 karakter; düzenlenen taslakta "metin elle düzenlendi" nedeni görünür, denetim kaydına yalnız karakter sayısı yazılır.
- Teklif taslağı (Aşama 5): talep ayrıntı sayfasında "Teklifi hazırla" katalogdan güncel fiyatla adet x birim fiyat ve genel toplamı hesaplayıp şablonlu bir teklif metni kurar; "Onaya gönder" taslağı Giden mailler'e koyar, onaylanınca müşteriye gider ve talep "Teklif verildi" olur. Çözülmemiş kalem, eski katalog, fiyatsız ürün ya da geçersiz adet varsa teklif kurulmaz. `GET/POST /api/requests/{anahtar}/quote`. Yeni şablonlar: `teklif_giris`, `teklif_kalem`, `teklif_gecerlilik`, `teklif_onay` (eski şablon dosyalarında yoksa varsayılan metin kullanılır). Talep kartı artık ham adedi de saklar; bu özellikten önce oluşmuş taleplerde teklif için adet okunamaz.
- Lisans değişti: MIT yerine kaynağı görülebilir, tüm hakları saklı lisans (`LICENSE`). Kod okunabilir; çalıştırmak, kopyalamak, değiştirmek, entegre etmek ve dağıtmak yazılı izin ister. Proje artık açık kaynak olarak tanıtılmaz.
- Ek okuma, 2. basamak: Tesseract kuruluysa (`tesseract` komutu ve Türkçe dil verisi) taranmış PDF ve PNG/JPEG/TIFF ekler yerelde okunur; veri makineden çıkmaz. OCR hata yapabileceği için yalnız katalog koduyla yazılmış siparişler kabul edilir, miktar yalnız rakam olmalı, güveni düşük tek bir satır bile ekin tümünü devre sokar. Tesseract yoksa davranış değişmez.
- Ek okuma, 1. basamak: `.xlsx`, CSV ve metin katmanlı PDF eklerden sipariş kalemleri kuralla okunur (model çağrılmaz, veri dışarı çıkmaz; isteğe bağlı paket `posta-asistan[ek]`). Başlıklar profil alanlarına bağlanır, kodla verilen satırlar katalogdan çözülür; emin olunmayan tek satır bile varsa hiçbir kalem alınmaz ve mail eskisi gibi devredilir (neden taslakta görünür). Ekten okunan kalem her zaman taslağa düşer, otomatik gitmez. Formül hesaplanmaz, makro ve zip bombası reddedilir, sınırlar: ek başına 5 MB, en çok 3 ek, 300 satır, 50 kalem. Okunabilir eklerin içeriği mail metniyle aynı süre saklanır.
- Müşteri hafızası (arka taraf): gönderici başına kısa kayıt (tarihler, mail sayısı, konular, ürün kodları, talep numaraları; metin yok), varsayılan 180 gün saklama (Gizlilik sayfasından ayarlanır), gönderici silmeyle birlikte silinir. `GET /api/customers`, `GET /api/customers/detail`.
- Cila doğrulaması sıkılaştı: şablonda olmayan iddia (teslim süresi, "en uygun", "her zaman", kalite/sertifika, rezerve) ve olumsuzluk değişimi (var/yok kayması) cilalı metni reddettirir; şablonlu metin gider.
- Devredilenlerden öğrenme: Firma bilgileri sayfası, "hazır cevap yok" diye size kalan genel soruları konulara eşleyip cevabı boş olan sık konular için yazma önerisi gösterir (kural tabanlı, model çağrısı yok). Cevabı yazılı olduğu halde seçilmeyen konular ayrıca bildirilir.
- Haftalık özet: biten son tam haftanın (pazartesi-pazar, UTC) sayımları önceki haftayla karşılaştırılarak panelde gösterilir; isteğe bağlı olarak her hafta bildirim webhook'una gönderilir (yalnız sayı ve konu adı, müşteri verisi yok). `GET /api/measure/weekly`, `PUT /api/settings/weekly-summary`.
- Ölçüm ekranı: İstatistik sayfası artık kategorileri (otomatik/taslak/size kalan/atlanan), konu kırılımını, devir nedenlerini ve giden cevapların sonradan ne olduğunu (gönderildi, iptal, silindi, bekliyor) gösterir. Yalnız sayımdır; doğruluk ya da başarı iddiası taşımaz. `GET /api/measure`.
- Birleştirmeli program şablonları: şablonda `birlestir` ile en çok 3 tablo birleştirilir (`ad.sutun` başvurusu); panel eşleme önerisi yerine hazır SELECT sorgularını üretip "elle sorgu" bölümüne koyar. Satılabilir stok işareti: programı zaten satılabilir stok veriyorsa sihirbazda işaretlenir (rezerve düşülmez); `satılabilir/kullanılabilir/available` adlı sütun otomatik önerilir. Örnekler: `program_sablonlari/ornek_erp*.yaml` (sahte veritabanlarının ikinci şeması).

- SQL Server bağlayıcısı (`connectors/mssql.py`, `pip install ".[mssql]"`, sürücü pymssql): PostgreSQL ve MySQL ile aynı sözleşme, panelde sihirbaz ve hazır şablon desteği. SQL Server'da salt okunur oturum olmadığı için güvence SELECT yetkili girişe ve sorgu denetimine dayanır; sertifika doğrulaması yoktur (`sslmode` yalnız disable/require). Sahte SQL Server: `scripts/sahte_stok_mssql`. Docker compose sürücüyü varsayılan olarak ekler (`POSTA_EKLER` ile çıkarılır).

- Hazır program şablonları: `program_sablonlari/<id>.yaml` bilinen bir programın tablo ve sütun adlarını taşır; panelde Stok programı sayfasında "Hazır program şablonu" seçilince gerçek şemaya uygulanır, bulunamayanlar listelenir, eşleme dolar (kaydetmez, sorguyu yine sihirbaz üretir). Her şablonun doğrulama durumu vardır (`dogrulandi` / `dogrulanmadi`); doğrulanmamış olanlar panelde uyarıyla görünür. Depoda yalnız deneme veritabanlarının şablonları var; Logo/Mikro/Netsis şablonu yok (SQL Server bağlayıcısı ve birleştirmeli şablon biçimi gerekir). Rehber: `docs/BAGLAYICI.md`.

- `posta baglayici liste|dene|ayarla|durum|kapat`: bağlayıcıları listeler; `dene` yalnız okur ve sayar, kaydetmez. Rehber: `docs/BAGLAYICI.md` (sözleşme, güvenlik modeli, en küçük örnek, stok güncel değilse ne olur).

- Stok bağlantısı çalıştırıcıya bağlandı: `connector` ayarı varsa çalıştırıcı her turda ürünü ve stoğu zamanı gelince bağlayıcıdan çeker (hata mail akışını durdurmaz, durum `connector_state` ayarında). Müşteriye giden cevaplar stoku stok katmanından alır; katman eskiyse (varsayılan 15 dakika) ya da hiç senkron olmadıysa cevapta stok sayısı yoktur, "güncel stok bilgisini teyit edip size dönüş yapacağız" yazılır ve görüşme insana düşer (yeni şablon anahtarı `stok_teyit`; özel şablon kullananlar eklemeli). Bağlayıcı ayarı yoksa davranış öncekiyle aynıdır (stok katalogdaki sütundan). Docker: `connectors/` klasörü imaja kopyalanır, compose'ta çalıştırıcıya salt okunur bağlanır; başka klasör için `POSTA_BAGLAYICILAR`.

- Takılabilir bağlayıcılar (`connector.py`): sunucudaki `connectors/` klasöründeki tek bir Python dosyası (`create(options)` → `products()` ve/veya `stock()`) ürünü ve stoğu firmanın programından okur. Ürünler mevcut katalog kapısından geçer (doğrulama, onay, sürüm); stok ayrı katmana yazılır ve ayrı zamanlanır (1 dakikadan itibaren). Bağlayıcı yalnız okur; her çağrı zaman aşımına bağlıdır; hata mesajı kullanıcıya iletilmez (bağlantı bilgisi sızmasın diye yalnız hata türü). Panelden kod yüklenemez. Örnek: `connectors/ornek_stok.py` + `scripts/sahte_stok_programi.py` (uydurma stok programı; "satılabilir stok" = eldeki - rezerve). Henüz çalıştırıcıya ve panele bağlı değil.

- Stok katmanı (`stock_layer.py`): stok, ürün kataloğundan ayrı, sürümsüz bir tabloda tutulur; her senkronun saati kayıtlıdır. Son başarılı senkron eşikten (varsayılan 15 dakika) eskiyse veya hiç olmadıysa ürünün stoku bilinmiyor sayılır, eski sayı söylenmez. Negatif/sayı olmayan miktar ve stoklu ürün sayısındaki ani düşüş reddedilir, önceki stok korunur. Henüz hiçbir yere bağlı değil (bağlayıcı ve panel sonraki adımlar).

- Depo yönetimi: `.github/CODEOWNERS` eklendi (her PR'a bakımcı incelemeci atanır); CONTRIBUTING'e birleştirme ve güvenlik bildirimi notu.

- Düzeltme: mailde yazıyla yazılmış miktar ("bin adet", "iki yüz elli") artık doğrulayıcıda kabul edilir. Eskiden model 1000 dediğinde "değer mailde geçmiyor" diye tüm mail insana devrediliyordu.

- Panel, Giden mailler: gitmeyi bekleyen ve gönderilemeyen cevaplarda da içerik görünür; her satırda "Gelen maili ve cevabı göster" açılır, müşterinin yazdığı mail (gönderen, konu, metin, ekler) ile asistanın cevabı yan yana okunur. Gelen mail, saklama süresi dolmuşsa "bulunamadı" denir.

- Düzeltme: `POSTA_OTOMATIK_GONDERIM` yalnız çalıştırıcı konteynerine verildiği için `.env`'de 0 yapınca panel "Otomatik gönderim: açık" göstermeye devam ediyordu; API konteynerine de verildi.

- Deneme süzgeci (devam): `POSTA_SADECE_SONRASI=2026-12-25T20:00+03:00` ile bu andan önce kutuya düşen mailler atlanır ve okundu yapılmaz (INTERNALDATE). Geçersiz değer sessizce yok sayılmaz, tur "ayar eksik" olur.

- Deneme süzgeci: çalıştırıcıya `POSTA_SADECE_GONDEREN=ad@alan.com` verilirse yalnız bu adreslerden gelen okunmamış mailler alınır (IMAP aramasında sunucu tarafında); kutudaki diğer maillere dokunulmaz, okundu yapılmaz. Değişken kaldırılınca normal çalışma.

- CI: Python 3.11/3.13 testleri ve ruff, panel tür denetimi/derlemesi, tüm sektör profillerinin ve demonun denetimi; ayrı bir iş akışı Docker imajlarını derler. README'ye rozet, CONTRIBUTING'e denetim tablosu. Test içe aktarmaları için `pythonpath` ayarı.

- Firma bilgileri: Başlarken'e adım eklendi; demo veritabanı iki örnek cevapla gelir; cevabı yazılmamış genel soruya ürün cümlesi yerine "Talebiniz ekibimize iletildi" gider.

- Firma bilgileri: panelde (Firma bilgileri sayfası) hazır sorular (ne iş yapıyorsunuz, adres, saatler, iletişim, kargo, iade, ödeme) ve kendi soruları için cevap yazılır; müşteri sorunca yazılan metin aynen gider. Ürün sorusuyla aynı mailde de çalışır. Cevapsız soru modele gösterilmez. `/api/company-info`.

- Türkçe çekim eklerine dayanıklı eşleşme: "yemek masanızın", "Egea'nın rüzgarlığı", "ayakkabıyı" gibi çekimli yazımlar artık değer doğrulamasında reddedilmiyor, katalogda ve sözlükte yalın değerle eşleşiyor (`turkish.py`, sözlüksüz basit kök bulucu; rakamlı belirteçler ve kısa sözcükler korunur). Her demo sektörüne çekimli yazımlı bir mail eklendi.

- Beş yeni sektörün her birine 8 örnek mail ve kayıtlı model yanıtı eklendi; `posta demo --profil <ad>` hepsinde çalışır (testli). Yanıt kaydı için `scripts/demo_kaydet.sh`. Yeni profillerin anlama ölçümü yapılmadı (docs/OLCUM.md).

- Hazır sektör profilleri: ayakkabı, matbaa, telefon aksesuarı, mobilya (otomotiv ve öncekilerle yedi). `posta profiller` listeler; `--profil` kısa ad kabul eder; Docker'da `POSTA_PROFIL`. Her profilin örnek kataloğu ve testi var.

- Katalog: panelden tek tek "Ürün ekle" (form profile göre kendini kurar, uyarı ve hata açıklamalı, her ekleme geri alınabilir sürüm). CSV başlıkları büyük/küçük harf, Türkçe harf, boşluk ve tire farkına takılmaz ("Birim Fiyat" = birim_fiyat); boş CSV şablonu indirilebilir. Yeni örnek sektör profili: otomotiv yedek parça (`profiles/oto_yedek_parca.yaml`, örn. Egea rüzgarlık). Profilde alana `etiket` verilebilir.

- Maliyet: katalogdaki modellerin fiyatı otomatik uygulanır (USD); elle fiyat yalnız listede olmayan modeller ve özel anlaşmalı fiyatlar için gerekir, elle girilen katalogun önüne geçer.

- Her görev (maili anlama, cevap üslubu) kendi servisini kullanabilir (örn. anlama DeepSeek, üslup Claude). Her servisin anahtarı ayrı saklanır; seçilen servisin anahtarı yoksa asistan durur, mail sessizce başka servise gitmez.

- Model listesi sağlayıcıların resmî sayfalarından yeniden derlendi (2026-12-25): Anthropic 16, OpenAI 24, Gemini 11, Groq 7, DeepSeek 2 model; fiyatlar eklendi, kapanmış modeller çıkarıldı, DeepSeek varsayılanı `deepseek-flash`. Panel güncelleme tarihini gösterir.

İlk sürüm (yalnız Türkçe).

- Çekirdek hat: ön eleme, hız sınırı, kişisel veri maskeleme, anlama (tek model çağrısı), normalizasyon, katalog sorgusu, şablonlu cevap, doğrulama, gönderim kararı.
- Profil tabanlı sektör desteği (bağlantı elemanları, halı yıkama örnekleri), katalog bağlayıcıları (CSV adresi, REST/JSON, SQLite, dosya, webhook).
- Panel: kuyruk, talepler, katalog güncelleme (doğrulama raporu, geri alma), istatistik, maliyet, bildirimler, ayarlar, gizlilik; çok kullanıcılı (yönetici/operatör), kilit ve atama.
- Model sağlayıcıları: Anthropic, OpenAI, Gemini, Groq, DeepSeek. Panelde modeller listeden seçilir (hızlı/dengeli/güçlü, fiyatlı); görev başına (maili anlama, cevap üslubu) ayrı model ve düşünme eforu; servisten güncel liste getirilebilir. Claude efor/düşünme ayarı resmi dokümana göre (`output_config.effort`, model başına düşünme kapatma kipi).
- Mail: IMAP/SMTP (TLS) ve Google/Microsoft OAuth; çalıştırıcı ve sağlık ucu.
- Saklama süresi ve gönderici verisi silme; e-posta güvenliği ve veri saklama belgeleri.
- Docker ve compose dosyaları (derlenmedi, bkz. docs/KURULUM.md).
