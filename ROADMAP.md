# Yol haritası

Bu belge sırayı ve her adımın ne zaman "bitti" sayılacağını söyler. Tarih vermez; sıra, bir öncekinin kapanmasına bağlıdır. Mevcut durum için [CHANGELOG.md](CHANGELOG.md), tasarım gerekçeleri için özel belge DESIGN ve özel belge PLAN.

## Değişmeyen ilkeler

Her adım bunlara uymak zorundadır; uymayan özellik eklenmez.

1. **Uydurma yok.** Fiyat, stok ve süre yalnız katalogdan gelir. Bilinmiyorsa soru sorulur veya insana devredilir.
2. **Cevap metnini model yazmaz.** Model niyet ve kalemi çıkarır; cevap şablonla yazılır ve doğrulanır.
3. **Model son çaredir.** Bir iş kuralla, SQL ile veya eşleştirmeyle yapılabiliyorsa modele gitmez. Modele gidecek her yeni özellik isteğe bağlı olur, kapalı gelir.
4. **Ölçülmeyen iddia yazılmaz.** Başarı oranı yalnız ölçüldüğü sektör için söylenir (özel belge OLCUM).
5. **Güvenli varsayılan.** Dış sisteme bağlanan her özellik yalnız okur, adres ve zaman aşımı denetler, sır panelde şifreli durur, sohbete ve loga yazılmaz.
6. **Küçük adım.** Her adım: test, yeşil CI, CHANGELOG satırı, belge, ayrı commit.

## Aşama 1: Stok ve ürün bağlantısı (v0.1'in ana özelliği)

Amaç: ürün ve stok, firmanın kendi programından otomatik gelsin; elle CSV yüklemek zorunlu olmasın.

Bugün zaten var: CSV adresi, REST/JSON, SQLite, dosya ve webhook bağlayıcıları (`catalog_sync.py`, `catalog_source.py`), zamanlama, doğrulama raporu, geri alma. Bu aşama onların üstüne kurulur, yeniden yazmaz.

**1a. Takılabilir bağlayıcı sözleşmesi**
- Küçük sözleşme: `ürünleri ver` ve `stok ver`. Sunucudaki `connectors/` klasöründen yüklenir.
- Panelden kod yükleme yoktur (güvenlik). Kendi koduyla bağlayan, sunucuya koyar.
- Örnek: sahte bir stok programı, sözleşme testi, "Kendi bağlayıcını yaz" rehberi.

**1b. Panelden veritabanı bağlantısı** (Katalog sayfasında "Bağlantılar")
- İlk sürüm PostgreSQL ve MySQL; SQL Server isteğe bağlı ek paket (**yapıldı 2026-12-27**: `connectors/mssql.py`, `pip install ".[mssql]"`).
- Bağlantı bilgisi şifreli; bağlantıyı dene; tablo veya sorgu seç, 10 satır önizleme.
- Sütun eşleme: sütun adlarından tahmin, kullanıcı düzeltir.
- Zamanlama 1-5 dakika; değişiklik gelince önce inceleme.
- Yalnız SELECT; adres/SSRF denetimi; zaman aşımı; satır sınırı.
- **Durum (2026-12-26):** PostgreSQL bağlayıcısı (`connectors/postgres.py`) yazıldı ve sahte PostgreSQL'e karşı denendi: salt okunur bağlantı, adres denetimi, zaman aşımı, satır sınırı, SSL kuralı. Parola şifreli saklanır (`POSTA_ANAHTAR`), ayara ve denetim kaydına yazılmaz; komut satırında ortam değişkeni de kullanılabilir. Panel API'si hazır (`/api/connector`: görünüm, dene/önizle, kaydet, sil, şimdi çek); sütun eşleme sihirbazının API'si de hazır (tablo listesi, ad tahmini, doğrulanmış sorgu üretimi); panel ekranı (Ürün bilgisi → Stok programı) yapıldı ve tarayıcıyla uçtan uca denendi. MySQL bağlayıcısı (`connectors/mysql.py`) da aynı biçimde yazıldı ve sahte MySQL'e karşı denendi. SQL Server yok.

**1c. Stok tazeliği**
- Her senkronun saati tutulur. Eşik süreden eskiyse asistan stok sayısı söylemez, "teyit edip döneceğiz" der ve görüşme panele düşer.
- Stok gösterimi firma ayarı: kesin sayı, bant (var / sınırlı / yok; varsayılan) veya söyleme. **Yapıldı** (panelde Stok programı sayfası).
- "Satılabilir stok" sütununu firma işaretler (eldeki stok ile satılabilir stok farklıdır). **Yapıldı** (2026-12-27): panelde "seçtiğim sütun zaten satılabilir stok" işareti; `satılabilir/kullanılabilir/available` adlı sütun varsa sihirbaz kendisi önerir.

**1d. Hazır program şablonları**
- Logo, Mikro, Netsis gibi programlar için şablon. Bakımcının elinde gerçek bir stok programı yoktur; bu yüzden her şablonun açık bir doğrulama durumu vardır: `dogrulandi` (hangi gerçek şemaya karşı denendiği yazılı) ya da `dogrulanmadi` (belge veya tahminden yazıldı, panelde uyarıyla görünür, hiçbir zaman "hazır" diye sunulmaz). Gerçek programla doğrulama yapılınca durum yükseltilir.
- **Durum (2026-12-27):** şablon mekanizması yapıldı (`program_sablonlari/*.yaml`, `src/posta/program_template.py`, panelde "Hazır program şablonu" seçimi, testli, sahte PostgreSQL ve MySQL'e karşı tarayıcıda denendi). Depoda yalnız deneme veritabanının şablonları var. **Birleştirmeli (join'li) şablon biçimi yapıldı** (`birlestir`, en çok 3 tablo; panel hazır SELECT sorgularını üretir; PostgreSQL, MySQL ve SQL Server'daki sahte ERP şemasına karşı tarayıcıda denendi). **Logo, Mikro, Netsis şablonları hâlâ yazılmadı:** gerçek şema olmadan tahminle yazılmaz; gerçek bir veritabanı gelince doğrulanarak ya da `dogrulanmadi` işaretiyle eklenir. Biçimin sınırı: süzgeç (WHERE) ve hesaplanmış sütun yok.
- Bağlantı, bu depodaki sahte bir stok veritabanıyla (PostgreSQL, uydurma şema, Docker ile ayağa kalkar) denenir ve testlenir.
- Cevap anında canlı sorgu bu aşamada yok; ilk sürüm senkron tabanlıdır.

**Bitti:** örnek veritabanından ürün ve stok panelden bağlanıp çekilir; stok eskiyince asistan sayı söylemez (testli); bağlayıcı yazma rehberi sıfırdan izlenip çalışır.

## Aşama 2: Ölçüm ve güven

Amaç: sistemin ne kadar işe yaradığı, kullanıcıya ve bakımcıya görünür olsun.

- Panelde ölçüm ekranı: otomatik giden, taslak, devredilen oranı; devir nedenleri; en çok devredilen konular. **Yapıldı** (2026-12-27): `src/posta/measure.py`, `GET /api/measure`, panelde İstatistik sayfası; giden cevapların akıbeti (gönderildi/iptal/silindi/bekliyor) dahil; yalnız sayım, başarı iddiası yok; bir haftalık sahte kayıtla testli.
- Haftalık özet (panelde ve isteğe bağlı mail). **Yapıldı** (2026-12-27, mail yerine mevcut webhook ile): panelde "Geçen hafta" kartı (önceki haftayla karşılaştırmalı); Ayarlar > Bildirimler'den açılırsa çalıştırıcı her hafta bir kez webhook'a yollar (hata olursa 1 saat sonra yeniden dener). Mail ile gönderim yapılmadı: ayrı alıcı adresi ve SMTP yolu gerektirir, istenirse eklenir.
- Devredilenlerden öğrenme: sık devredilen bir soru için "firma bilgisi cevabı yaz" önerisi (kuralla, modelsiz). **Yapıldı** (2026-12-27): `src/posta/learning.py`, `GET /api/company-info/suggestions`, Firma bilgileri sayfasında öneri kutusu. "Genel soru: hazır cevap yok" diye size kalan maillerin metni (saklama süresi dolmadıysa) sabit anahtar kelime tablosuyla hazır konulara eşlenir; cevabı boş konu en az 2 mail alırsa yazılması önerilir. Yalnız yedi hazır konu için anahtar kelime var; özel eklenen konular önerilmez. Çıktıda mail metni yok.
- Cila katmanına "yeni iddia ekleme" kuralı. **Yapıldı** (2026-12-27): `polish.verify` artık şablonda olmayan teslim/süre vaadi, fiyat övgüsü, mutlaklık, kalite iddiası ve rezerve/taahhüt sözlerini ve olumsuzluk değişimini ("yok" ile "var" kayması) reddeder; reddedilirse şablonlu metin gider. Kayıtlı 30 gerçek cila çiftine karşı ayarlandı: yeni yanlış ret yok. **Demo kayıtları yeniden alınmadı:** istem metni değişmediği için eski kayıtlar geçerli; istem sıkılaştırılırsa (kayıt anahtarı değişir) gerçek model çağrısıyla `scripts/demo_kaydet.sh` gerekir.

**Bitti:** bir haftalık kayıttan ölçüm ekranı doğru sayıları gösterir (testli); rakamlar arayüzde başarı iddiası olarak sunulmaz, yalnız sayım olarak.

## Aşama 3: Müşteri hafızası

Amaç: aynı müşteri ikinci kez yazınca baştan anlatmak zorunda kalmasın.

- Gönderici bazında geçmiş: önceki sorular, ilgilendiği ürünler, verilen cevaplar.
- Kural tabanlı; model hafızası yok.
- Hafıza ham mail değil, kısa kayıttır: ilgilendiği ürünler, açılan talepler. Varsayılan saklama **180 gün**, panelden ayarlanır. Mail içeriği için genel saklama süresi (varsayılan 30 gün) aynen geçerlidir; hafıza onu uzatmaz.
- Gönderici verisini silme (özel belge VERI-SAKLAMA) hafızayı da siler.
- Panelde görüşme ekranında "bu müşteri daha önce" bölümü. (Panel kısmı "Panel yeniden düzenleme" bölümünde, Müşteriler sayfası ve yan panel olarak en son yapılır; Aşama 3'te yalnız arka taraf ve API yapılır.)

**Bitti:** tekrar yazan müşteride önceki talep panelde görünür; silme isteği hafızayı da siler; 180 günü dolan kayıt temizlenir (testli).

**Durum (2026-12-27):** arka taraf yapıldı: `src/posta/memory.py`, çalıştırıcıdan kayıt, 180 gün (ayarlanır) temizlik, gönderici silmeyle birlikte silinme, `GET /api/customers` ve `/api/customers/detail`, Gizlilik sayfasında süre ayarı (testli, tarayıcıda denendi). Kalan: Müşteriler sayfası ve yan panel, "Panel yeniden düzenleme" bölümünde en sonda.

## Aşama 4: Ek okuma

**Durum:** 1. basamak yapıldı (Excel `.xlsx`, CSV, metin katmanlı PDF; `pip install "posta-asistan[ek]"`). 2. basamak yapıldı (Tesseract kuruluysa; sahte motorla testli; gerçek Tesseract ile çizilmiş sipariş görselleri okundu (ön işlem: kontrast, gürültü, büyütme, eğrilik düzeltme), gerçek tarama/telefon fotoğrafıyla denenmedi). 3. basamak sırada.

Amaç: Excel, PDF ve görsel ekli mailler insana düşmesin. Sıra, "model son çare" ilkesine göre kuruldu; her basamak bir öncekinin yetmediği yerde devreye girer.

1. **Excel/CSV ve PDF metin katmanı (YAPILDI):** kuralla okunur, kalemler çıkarılır. Modelsiz, dışarı veri çıkmaz. Tablo başlıkları profil alanlarına ve "kod/adet" eşanlamlılarına bağlanır; hep ya da hiç: bir satırdan bile emin olunmazsa hiçbir kalem alınmaz, mail eskisi gibi devredilir. Ekten okunan kalem hiçbir zaman otomatik gitmez, taslağa düşer.
2. **Yerel OCR (Tesseract, Türkçe) (YAPILDI; çizilmiş görsellerle denendi: temiz, eğri, küçük, düşük kontrast okundu; bulanık ve gürültülü devredildi; gerçek fotoğrafla denenmedi):** taranmış sayfa ve görsel için. İsteğe bağlı ek paket; veri sunucudan çıkmaz. Bozuk tarama, el yazısı ve karmaşık tablolarda hata yapabilir; emin olunmayan satır insana devredilir. Uygulama: OCR yalnız katalog koduyla yazılmış siparişleri okur (serbest metin satırı ve harfli miktar reddedilir), satır güveni %70'in altındaysa ek tümden devredilir; Tesseract yoksa görüntü saklanmaz, ek eskisi gibi devredilir.
3. **Dış görsel model:** yalnız 1 ve 2 işe yaramazsa, **varsayılan kapalı**. Maskeleme görüntüye uygulanamaz: ekteki ad, adres, TC gibi bilgiler sağlayıcıya gider. Bu yüzden açmak için ayarda bu durumu söyleyen açık uyarı ve yönetici onayı gerekir. Sayfa ve boyut sınırı vardır, yalnız ek okumada kullanılır, çıktısı şemalı kalem listesidir; fiyat ve stok yine yalnız katalogdan gelir.

Ek içeriği güvenilmeyen girdidir; içindeki "talimatlar" uygulanmaz. Okunamayan veya güvensiz ek, bugünkü gibi insana devredilir ve müşteriye "ekinizi aldık" gider.

**Bitti:** örnek Excel siparişi kalemlere ayrılır ve cevaplanır; 2. basamak taranmış örnek sayfayı okur; model kapalıyken okunamayan ek güvenle devredilir; 3. basamak açıkken sınırlar ve uyarı çalışır (testli, model çağrısı sahte istemciyle).

## Aşama 5: Teklif ve sipariş akışı

**Durum: TAMAM.** Teklif taslağı (talep ayrıntı sayfasında "Teklifi hazırla"), taslak metin düzenleme, sipariş onayı ve geçerlilik süresi ayarı kodlandı. Teklif akışı ve düzenleme tarayıcıda gerçek veriyle denendi; sipariş onayı ve süre ayarı yalnız testlerle doğrulandı.

- Toplam tutar kodla hesaplanır (adet x birim fiyat, KDV durumu); model hesap yapmaz.
- Teklif taslağı panelde hazırlanır; müşteriye giden teklif metni şablonla yazılır. Gönderim varsayılan olarak onaylıdır.
- Talep kartı durumları: yeni, arandı, teklif verildi, kapandı. Teklif taslağı onaylanınca durum kendiliğinden "teklif verildi" olur.
- Yapıldı: fiyat ve toplamlar teklif anında katalogdan yeniden okunup hesaplanır; çözülmemiş kalem, eski katalog, fiyatsız ürün ya da geçersiz adet varsa hiç teklif kurulmaz; stok yetersizliği ve fiyat değişikliği uyarı olarak gösterilir. Geçerlilik süresi panelde Ayarlar > Teklif'ten 1-90 gün arasında ayarlanır (varsayılan 7).
- Yapıldı: Giden mailler'de onay bekleyen her taslağın metni "Metni düzenle" ile değiştirilebilir (yalnız onaydan önce; düzenlenen taslağa "metin elle düzenlendi" işareti düşer, denetim kaydına metin yazılmaz).
- Yapıldı: sipariş onayı. Teklif verilmiş bir talebin konuşmasında müşteri kısa ve açık bir onayla dönerse ("onaylıyorum", "kabul ediyoruz", "sipariş verelim") kart "sipariş onaylandı" olur ve "ekibimize iletildi" cevabı TASLAK olarak insana düşer; kendiliğinden gitmez. Model kullanılmaz, kural tabanlıdır ve temkinlidir: soru, değişiklik isteği, "ama/fakat", olumsuzluk, fiyat/adet konuşması ve 14 kelimeyi aşan metin onay sayılmaz. Onay yalnız talep "teklif verildi" durumundaysa işlenir. Sipariş onaylanmış ya da kapanmış kart, sonradan onaylanan yeni bir teklif taslağıyla geri alınmaz.

**Bitti:** bir talepten teklif taslağı çıkar, rakamlar doğrulanır, insan onayıyla gider.

## Aşama 6: Müşteriye özel fiyat

- Müşteri veya müşteri grubu bazında iskonto ve özel fiyat listesi, firma tarafından panelde tanımlanır.
- Asistan yalnız tanımlı fiyatı söyler; pazarlık yapmaz, indirim sözü vermez.
- Gönderen doğrulaması (özel belge EPOSTA-GUVENLIGI) başarısızsa özel fiyat gösterilmez.

**Bitti:** tanımlı müşteriye özel fiyat gider, tanımsız ve doğrulanamayan göndericiye liste fiyatı gider (testli).

**Durum: KODLANDI.** Panelde "Müşteri fiyatları" sayfası (yalnız yönetici): ad, e-posta adresi ya da `@alanadi.com` eşleşmesi, iskonto yüzdesi ve ürün koduna göre özel fiyat. Ürüne özel fiyat iskontodan önce gelir; fiyat iki ondalığa yuvarlanır, toplam bu fiyatla hesaplanır. Özel fiyat YALNIZ SPF/DKIM/DMARC doğrulaması geçen göndericiye uygulanır; tanımsız, doğrulanamayan ve kimlik bilgisi olmayan göndericiye liste fiyatı gider. Herkese açık posta alanları (gmail.com vb.) alan adıyla tanımlanamaz. Talep kartı hangi tanımın uygulandığını saklar; teklif aynı fiyatı kullanır, tanım silinmişse liste fiyatına döner ve uyarı verir. Gerçek posta sunucusundan gelen doğrulama başlığı ile denenmedi (testlerde sahte başlık).

## Aşama 7: Başka kanallar

**Durum:** web formu YAPILDI (2026-12-27); WhatsApp araştırıldı, kurulmadı (aşağıdaki nota bakın).

- WhatsApp araştırması (2026-12-27, yalnız arama sonuçlarından; Meta'nın kendi sayfaları açılıp satır satır okunmadı): resmi yol Meta'nın WhatsApp Business Platform (Cloud API); fiyat 1 Temmuz 2025'ten beri mesaj başına ve kategoriye (pazarlama, hizmet-bilgi, doğrulama, servis) göre, ülke bazlı fiyat listesiyle. Müşteri yazdıktan sonraki 24 saat içinde cevap serbest, pencere dışında onaylı şablon gerekir. Meta Business hesabı doğrulaması (şirket belgesi) gerekir; Türkiye için belge listesi ve süre bulunamadı (bir aracı firma 2-5 iş günü diyor, resmi değil). Türkiye fiyatları ve servis mesajlarının ücretsiz kalıp kalmayacağı (2026'daki değişiklik) DOĞRULANMADI. KVKK/VERBİS yükümlülüğü ayrıca bakılmalı. Karar: kurulum, Meta Business hesabı ve doğrulanmış bir şirket kimliği olmadan başlamaz (şirket kimliği henüz yok); önce Meta'nın güncel fiyat sayfası ve Türkiye belge listesi okunur.
- Web formu: Ayarlar > Web formu. Varsayılan kapalı; yönetici izinli site adreslerini yazar (tüm siteye izin verilemez). `POST /api/public/web-form` gönderimi `Email`e çevirip normal kuyruğa koyar, çekirdek kanalı bilmez; cevap formdaki adrese mail gider. Formdaki adres doğrulanamadığı için cevap HİÇBİR ZAMAN kendiliğinden gitmez, taslak olarak insana düşer. Ad, adres ve düz metinden başka bir şey (başlık, ek, HTML) kabul edilmez; istemci başına saatte 5, form toplamı saatte 100 sınırı, gizli tuzak alanı. Panelde kopyalanabilir form kodu var. Tarayıcıda (ayrı bir siteden CORS ile) denendi: izinsiz site engellendi, izinli site kabul edildi. Denenmedi: gerçek bir web sitesine gömülü form; ters vekil (proxy) arkasında istemci adresi (doğrudan bağlantı adresi sayılır, vekil arkasında herkes tek istemci görünür ve hız sınırı birlikte dolar).

- Web formu ve WhatsApp, aynı çekirdeği kullanan ek `MailSource` benzeri kaynaklar olarak.
- Çekirdek kanal bilmez; kanal ayrıntısı bağlayıcıda kalır (özel belge PLAN ilke 9-10).
- WhatsApp için resmi iş API'si koşulları ve maliyeti aşama başında araştırılır; çalışmayan bir yol kurulmaz.

## Panel yeniden düzenleme (en son yapılır)

Karar (2026-12-27): panel kalabalıklaştı (İstatistik sayfası çok uzun, Aşama 3 de eklenecek). Bu iş **tüm aşamalardan sonra**, Aşama 0'dan hemen önce yapılır; o zamana kadar yeni ekranlar mevcut sayfalara eklenir, sonra topluca düzenlenir. Amaç: kolay kullanım.

İlkeler:
- **Tamamen Türkçe.** Ekranda, düğmede, hata mesajında, boş durum metninde İngilizce sözcük kalmaz. Teknik terim gerekiyorsa Türkçesi yazılır ("webhook" yerine "bildirim adresi", "token" yerine "erişim anahtarı" gibi). Son adımda panelin tüm metinleri taranır, İngilizce kalan yer listelenip düzeltilir.
- **Mevcut stil korunur**, Quantum Command Center'ın yalnız yapısı örnek alınır: liste yerinde kalır, ayrıntı sağdan açılan yan panelde görünür. İki ürünün görünümü karıştırılmaz.
- **Tek yan panel bileşeni:** müşteri, talep ve giden mail ayrıntıları aynı sağdan açılan panelle gösterilir.
- **Sayfalar bölünür, her sayfa tek iş yapar.** Uzun sayfa yerine yan menüde ayrı sayfalar.

Yapılacaklar:
- [x] **Müşteriler** sayfası (Günlük iş grubunda): gönderici listesi ve sağdan açılan yan panel (ilgilendiği ürünler, konular, önceki talepler). Talep ayrıntısında "Bu müşterinin önceki yazışmalarına bak" bağlantısı aynı paneli açar (`/musteriler?adres=`).
- [x] **İstatistik üç sayfaya bölündü** (Raporlar grubunda): Özet, Konular ve nedenler, Haftalık özet. Firma bilgileri öneri kutusu yerinde kaldı.
- [x] Talep listesinde müşteri ayrıntısı ve giden mail listesinde gelen mail/cevap ayrıntısı aynı yan panel bileşeninde (`SidePanel`) açılır; Esc ile kapanır. Talep ayrıntı sayfası da aynı `RequestDetail` bileşenini kullanır.
- [x] **Türkçe taraması:** webhook, jeton, "REST adresi", "token" gibi ekranda görünen sözcükler Türkçeleştirildi ya da yanına Türkçe açıklama eklendi; Etkinlik geçmişindeki 17 eksik işlem kodu Türkçe etiketlendi. Kalanlar bilerek: dış sitelerin kendi menü adları (Slack'in "Incoming Webhook", Google'ın "Get API key"), teknik kısaltmalar (IMAP, SMTP, OAuth, CSV, API) yanlarında Türkçe açıklamayla, "token" yalnız parantez içinde "metin birimi (token)".
- [x] Yeni yapı tarayıcıda geçici veritabanıyla gezildi: 15 sayfanın hepsi iki ekran boyunu aşmıyor (en uzunu Web formu, 1,5 ekran); üç yan panel (talep, giden mail, müşteri) açılıp kapanıyor; dar ekranda (390 px) panel sığıyor.
- [ ] Yeni kullanıcı gözüyle "bunu nereden yaparım" testi: bir insan tarafından yapılmadı; yalnız ben gezdim.

**Bitti (insan testi hariç):** panelde İngilizce metin kalmadı (tarama listesiyle kanıtlı); hiçbir sayfa iki ekran boyundan uzun değil; müşteri, talep ve giden mail ayrıntıları aynı yan panelden açılıyor.

## Aşama 0: Yayına hazırlık ve ilk sürüm (v0.1) (en sona ertelendi)

Durum (2026-12-27): ertelendi, acelesi yok; diğer aşamalar bittikten sonra yapılır. Hazır olan maddeler: `docker compose up` sıfırdan denendi (2026-12-26).

Sıra: Aşama 1 (stok bağlantısı) önce biter, README ve ilk sürüm ondan sonra yazılır; böylece README yeni özelliği bir kez anlatır. Amaç: depo, kendini ilk kez gören biri için anlaşılır ve dürüst olsun.

- [ ] `LICENSE` içindeki telif sahibi adı ve iletişim adresi dolduruldu; yayımlamadan önce bu adres hâlâ doğru mu bakılır ve lisans metni bir avukata gösterilir. README'de "açık kaynak" denmez.
- [ ] README yeniden yazılır: ne olduğu ilk ekranda, ekran görüntüleri, 60 saniyelik demo, mimari şeması, sınırlar. (Mevcut sürümde neyin zayıf olduğu bakımcıdan öğrenilecek.)
- [ ] README'de ek okuma anlatılır: `pip install "posta-asistan[ek]"`, taranmış ek için Tesseract kurulumu (macOS: `brew install tesseract tesseract-lang`), hep-ya-da-hiç ilkesi, ekten okunan kalemin hep taslağa düşmesi, OCR'ın yalnız katalog koduyla sipariş okuması, bulanık görselin devredilmesi, gerçek fotoğrafla denenmediği (açık sınır), model çağrısı olmadığı, ek içeriğinin mail metniyle aynı sürede saklandığı.
- [ ] özel belge PROFIL: yeni sektör profili yazma rehberi, `posta profil-kontrol <dosya>` komutu (alan, birim ve sözlük hatalarını gösterir).
- [x] `docker compose up` sıfırdan denenir, özel belge KURULUM buna göre düzeltilir.
- [x] Gerçek posta kutusu denemesinin bulguları belgelenir (ne çalıştı, ne devredildi). Bulgular: 2026-12-25, Gmail, 16 haneli uygulama parolasıyla (OAuth değil), kendi hesabımızdan gönderilen test mailleri alındı; bir şikayet/sipariş sorusuna otomatik cevap yaklaşık 4 dakika sonra gitti (ekran görüntüsüyle doğrulandı). Tek hesap ve birkaç test maili; kaç mailin işlendiği ve hangilerinin devredildiği o gün kaydedilmedi, o yüzden bu madde "çalıştı" der, oran vermez. Microsoft 365 ve OAuth ile Gmail gerçek hesapla denenmedi.
- [x] Yeni sektörlerin (ayakkabı, halı yıkama, matbaa, telefon aksesuarı, mobilya, otomotiv) anlama ölçümü yapılır ya da README'de "ölçülmedi" kalır. Yapıldı (2026-12-28): profil başına 20 sentetik mail, Haiku 5.5, tek koşu; sonuç README'de.
- [ ] Sürüm etiketi `v0.1.0` (Aşama 1 ve bu aşamanın maddeleri bitince).

**Bitti:** temiz bir makinede README'deki komutlarla demo çalışır; CI yeşil; sınırlar bölümü gerçek durumu söyler.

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

## Alınan kararlar (2026-12-26)

- **Stok programı şablonları:** bakımcının gerçek şemaya erişimi yok; şablon yazılmaz, bağlantı sahte stok veritabanıyla denenir. Şablonlar doğrulanmış katkıyla gelir.
- **Müşteri hafızası saklama süresi:** 180 gün, panelden ayarlanır; mail içeriğinin süresi ayrıdır.
- **Taranmış belge:** metin katmanı, sonra yerel OCR, en son isteğe bağlı dış görsel model (varsayılan kapalı, açık uyarılı).

- **Özel fiyat tanımları (Aşama 6):** özel belge VERI-SAKLAMA tablosunda ayrı satır olarak anılır. Firma yapılandırması olduğu için saklama süresiyle otomatik silinmez; "bir göndericinin verisini sil" komutu o adrese bağlı tanımı da siler. Alan adı veya grup bazlı tanımlar kişisel veri sayılmaz.
- **Dış görsel model (Aşama 4):** yeni sağlayıcı eklenmez. Mevcut sağlayıcılardan, resmî dokümanda görsel girdi desteği o gün doğrulananlar kullanılabilir. "Ek okuma" ayrı bir görevdir: kendi servisini ve anahtarını seçer, anahtar yoksa durur, başka servise sessizce gitmez.

## Açık sorular

Şu an yok. Yeni sorular ilgili aşama başlarken buraya yazılır.
