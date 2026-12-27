# Veri saklama ve silme

> **Bu belge hukuki danışmanlık değildir.** Kişisel verilerin işlenmesine ilişkin sorumluluk (aydınlatma metni, saklama gerekçesi,
> veri sorumlusu yükümlülükleri) projeyi kendi mail kutusunda çalıştıran **işletmeye** aittir. Burada yalnız yazılımın ne yaptığı anlatılır.

## Ne saklanır

| Veri | Nerede | İçerik |
|---|---|---|
| Gelen mail | kuyruk (`mails.email_json`) | gönderen, konu, metin, başlıklar; okunabilir ekler (xlsx/csv/pdf, en çok 5 MB) içeriğiyle |
| Giden mail / taslak | `outbox` | alıcı, konu, gövde, başlıklar |
| Görüşme | `conversations` | iletişim bilgisi (ad, e-posta, telefon, firma), aşama, sayaçlar |
| Talep kartı | `requests` | iletişim bilgisi, istenen kalemler, durum |
| Hız sınırı olayları | `events` | gönderen adresi ve alan adı, zaman |
| Atama | `conv_claim` | görüşme anahtarı, atanan kullanıcı |
| İstatistik | `mail_outcome`, `model_call` | **kişisel veri yok**: sonuç, niyet, token sayıları |
| Denetim kaydı | `audit_log` | kim, ne zaman, ne yaptı; **müşteri içeriği ve adresi yazılmaz** |

Modele giden metinde ad, e-posta, telefon, IBAN gibi kişisel veriler önceden maskelenir (varsayılan açık). Maske eşleşmeleri kalıcı
tabloya yazılmaz; yalnız işlem sırasında bellekte tutulur. Maskeleme kural tabanlıdır: serbest metindeki ad ve adresleri her zaman
yakalayamaz (sınırlar README'de listelenir).

## Saklama süresi

- Varsayılan **30 gün**, panelde Gizlilik ekranından 1–3650 gün arası ayarlanır.
- Çalıştırıcı (`posta calistir`) açıkken günde bir kez, ya da elle: panelde "Şimdi temizle" veya `posta gizlilik` komutu.
- Süre dolunca silinenler: bitmiş mailin içeriği, bitmiş giden mailin alıcı/konu/gövdesi, kapanmış talepler, talebi olmayan eski görüşmeler,
  3 günden eski hız sınırı olayları.
- **Kalanlar:** satırların kendisi (durum, sayı, zaman damgası) anonim istatistik olarak kalır. Bekleyen taslaklar, planlı cevaplar ve
  **açık (kapanmamış) talepler** silinmez; talebi kapatmak sizin kararınızdır.
- Mailin tekrar işlenmesini önleyen `Message-ID` kaydı kalır (teknik tanımlayıcıdır; mail içeriği değildir).

## Müşteri hafızası

Aynı adres tekrar yazınca yöneticiye "bu müşteri daha önce" bilgisini göstermek için her göndericinin kısa bir kaydı tutulur: adres, ilk ve son yazış tarihi, mail sayısı, konu sayıları (stok, fiyat, teklif...), sözü geçen ürün kodları (en çok 20) ve açılan talep numaraları (en çok 20). **Mail metni, cevap metni, ad ve telefon tutulmaz.** Hafıza müşteriye giden cevabı değiştirmez; yalnız panelde gösterilir.

- **Süre:** son yazıştan itibaren varsayılan **180 gün** (Gizlilik > Müşteri hafızası süresi, 1-3650). Mail içeriğinin genel süresini (varsayılan 30 gün) uzatmaz; mail içeriği o süre dolunca hafıza kaydı durdukça silinir.
- **Temizlik:** çalıştırıcı günde bir kez, `posta gizlilik` komutu ve "Şimdi temizle" düğmesi süresi dolan hafıza kayıtlarını da siler.
- **Silme:** bir göndericinin verisini silmek hafıza kaydını da siler; silme kaydından yeniden uygulama da aynı şekilde.
- Ön elemeye takılan (otomatik, bülten) ve hız sınırına takılan mailler hafızaya girmez.

## Bir göndericinin verisini silme

Panel: Gizlilik > "Bir göndericinin tüm verisini sil". Komut satırı: `posta gizlilik --adres kisi@ornek.com`.

Silinenler: o adrese ait mail içerikleri, o adrese giden mailler ve taslaklar (bekleyen otomatik cevap iptal olur), görüşme, talep, atama ve
hız sınırı kayıtları. İşlem tek bir işlemde yapılır (yarım kalmaz). Yalnız yönetici yapabilir; denetim kaydına adres yazılmaz, yalnız silinen
kayıt sayısı yazılır.

## Yedekler ve "silinen veri geri gelmesin"

Silme canlı veritabanında geçerlidir; **yedek dosyaları bu işlemden etkilenmez**. Bu yüzden:

1. **Yedeklerin ömrü saklama süresinden uzun olmasın** (örneğin saklama 30 gün ise yedekler en fazla 30 gün saklanıp silinsin).
2. Bir adres silindiğinde adresin kendisi değil **tuzlu SHA-256 özeti** "silme kaydı" olarak tutulur.
3. Yedekten geri yüklerseniz silinen veri geri gelmiş olabilir. Geri yüklemeden sonra `posta gizlilik --yeniden-uygula` çalıştırın; silme kaydındaki
   her adresin verisi yeniden silinir. Yedekte silme kaydı yoksa, canlı sistemden aldığınız listeyi önce içe aktarın:
   `posta gizlilik --disa-aktar silinenler.txt` (canlıda) ve `posta gizlilik --ice-aktar silinenler.txt` (geri yüklenen sistemde).
   Bu dosyayı yedek dosyalarıyla **aynı yerde saklamayın** (özetler tahmin edilebilir adreslerle eşleştirilebilir).

## Üçüncü taraflar

- Maskelenmiş mail metni ve katalog sorgusu **seçtiğiniz model sağlayıcısına** (Anthropic, OpenAI, Gemini) gönderilir; ham ad/telefon/e-posta gönderilmez.
  Sağlayıcının kendi saklama ve eğitim politikasını ayrıca inceleyin; kurumsal sözleşme veya "eğitimde kullanma" kapatma seçeneği için sağlayıcınıza bakın.
- Webhook bildirimi yalnız sayı içerir (ad, adres, metin yok).
- Mail sağlayıcınız (IMAP/SMTP/OAuth) mailleri zaten kendi sunucusunda tutar; bu yazılım orada silme yapmaz.

## Sınırlar (dürüstçe)

- Şifreleme **veritabanı dosyasının tamamını** değil, yalnız anahtar/parola gibi sırları kapsar. Disk şifrelemesi ve dosya izinleri sunucu tarafında sizin sorumluluğunuzdadır.
- Serbest metin içindeki kişisel veriler (örneğin mail gövdesinde geçen bir isim) yalnızca o mailin içeriği silindiğinde veya adres silindiğinde gider.
- Bu belge KVKK/GDPR uyumluluğu garantisi vermez.
