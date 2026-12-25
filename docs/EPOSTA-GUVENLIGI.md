# E-posta güvenliği ve teslim edilebilirlik

Bu belge iki şeyi anlatır: (1) cevapların spam klasörüne düşmemesi için alan adınızda yapmanız gerekenler, (2) asistanın kendi kendini
sınırlamak için aldığı önlemler. Bunlar bir hukuki veya teslimat garantisi değildir; sağlayıcınızın güncel belgelerine bakın.

## 1. Kendi alan adınızdan gönderim

Asistan, bağladığınız posta kutusundan (kendi alan adınızdan) cevap yazar. Başkasının alan adıyla veya genel bir "no-reply" adresiyle
göndermeyin. Cevabın `From` adresi, panelde girdiğiniz posta kutusu adresidir.

## 2. SPF, DKIM ve DMARC kayıtları

Bu üç kayıt alıcı sunucuya "bu mail gerçekten bu alan adından geldi" der. **Asistan bunları sizin yerinize kurmaz ve kurulumunuzu denetlemez**;
kayıtlar alan adı (DNS) ve mail sağlayıcı ayarlarınızdadır.

| Kayıt | Ne yapar | Nasıl kurulur |
|---|---|---|
| SPF | Alan adınız adına hangi sunucuların mail atabileceğini listeler | DNS'e bir `TXT` kaydı; mail sağlayıcınızın verdiği `include:` satırını ekleyin |
| DKIM | Gönderilen maili imzalar | Sağlayıcı yönetim ekranından anahtar üretilir, verilen `TXT`/`CNAME` kaydı DNS'e eklenir |
| DMARC | SPF/DKIM başarısız olursa alıcının ne yapacağını söyler | `_dmarc.alanadiniz.com` altında `TXT`; önce `p=none` ile izleyin, sonra sıkılaştırın |

Doğrulama: kendinize (Gmail gibi başka bir sağlayıcıdaki adrese) asistan kutusundan bir mail attırın, mailin "özgün iletiyi göster / orijinali
göster" ekranında SPF, DKIM ve DMARC'ın üçünün de `PASS` olduğunu görün. Alan adı kayıtlarını ayrıca alan adı denetim araçlarıyla kontrol edebilirsiniz.

## 3. Gönderim limitleri

- Mail sağlayıcıları (Gmail, Microsoft 365, barındırma firmaları) günlük ve dakikalık gönderim sınırı uygular; sınırlar plana göre değişir ve
  değişebilir. **Güncel rakam için sağlayıcınızın belgesine bakın.** Sınır aşılırsa gönderim hata verir; asistan bunu geçici hata sayıp artan
  beklemeyle yeniden dener, kalıcı hatayı panelde "başarısız gönderim" olarak gösterir.
- Asistanın kendi tavanı sağlayıcı sınırının altında olmalıdır. Varsayılanlar (kodda, `limits.py`): bir günde en fazla **500 otomatik
  gönderim**, bir göndericiden saatte en fazla **10**, bir alan adından saatte en fazla **50** mail işlenir. Tavan dolunca cevap otomatik
  gitmez, taslağa düşer (insan onayı bekler). Bu değerler henüz panelden değiştirilemez; sağlayıcı sınırınız 500'ün altındaysa
  `RateLimits(daily_auto_sends=...)` değerini düşürün.

## 4. Otomatik cevapların spam sayılmaması

Asistanın uyduğu kurallar (hepsi kodda uygulanır ve testlidir):

- **Yalnız gelen maile cevap.** Sistem hiçbir zaman kendi başına yeni bir konuşma başlatmaz, toplu veya soğuk gönderim yapmaz.
- **Doğru zincir başlıkları:** cevapta `In-Reply-To` ve `References` bulunur; mail müşterinin konuşmasının içinde görünür.
- **`Auto-Submitted: auto-replied`:** otomatik cevaplar bu başlıkla işaretlenir; böylece başka otomatik sistemlerle cevap döngüsüne girilmez.
- **Otomatik gönderilmiş mailere cevap yok:** `Auto-Submitted`, `Precedence: bulk/list`, `List-Unsubscribe`, `List-Id`, geri dönen ve tatil
  cevapları ön elemede ayrılır, cevaplanmaz.
- **Döngü koruması:** bir görüşmede en fazla 6 otomatik cevap; sınır aşılınca insan devralır.
- **Gönderen doğrulama:** gelen mailin SPF/DKIM/DMARC sonucu başarısızsa veya başlık yoksa cevap otomatik gitmez, taslağa düşer. Böylece
  başkasının adresini taklit eden sahte mail, masum kişiye cevap yağdırmaz (backscatter). Doğrulama, **kendi mail sunucunuzun** eklediği
  `Authentication-Results` başlığına dayanır; gönderenin kendi yazdığı sahte başlık altta kalır ve yok sayılır.
- **Gönderim gecikmesi:** otomatik cevap varsayılan 3 dakika sonra gider; bu sürede panelden iptal edilebilir.
- **Başlık enjeksiyonu:** satır sonu içeren konu/başlık değerleri reddedilir.
- **Yalnız şifreli bağlantı:** IMAP 993 (TLS), SMTP 465 (TLS) veya 587 (STARTTLS zorunlu); sertifika doğrulanır, düz metin bağlantı kurulmaz.

## 5. Parola ve OAuth

- Mail parolası ve OAuth jetonları veritabanında şifreli saklanır; şifreleme anahtarı (`POSTA_ANAHTAR`) veritabanında değil sunucu ortamındadır.
- Gmail ve Microsoft 365 için mümkünse OAuth kullanın (uygulama şifresi yerine). Gmail için `https://mail.google.com/` kapsamı gerekir;
  Google bunu "hassas kapsam" sayar ve uygulamanız için doğrulama isteyebilir. Microsoft 365'te kutu için "Authenticated SMTP" açık olmalıdır.
