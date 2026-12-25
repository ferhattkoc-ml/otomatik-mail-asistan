"use client";

import { Loading, Notice, PageHead } from "@/components/ui";
import { useSettings } from "@/lib/useSettings";

export default function AutoSendSettings() {
  const { s, error } = useSettings();
  if (!s) return error ? <Notice kind="error">{error}</Notice> : <Loading />;
  const on = s.auto_send.enabled;
  return (
    <>
      <PageHead back={{ href: "/ayarlar", label: "Ayarlar" }} title="Otomatik gönderim"
        lead="Asistanın emin olduğu cevapları kendiliğinden göndermesi ya da hepsini önce sizin onayınıza bırakması." />
      <div className="card">
        <p><span className={`badge ${on ? "ok" : "danger"}`}>{on ? "Açık" : "Kapalı"}</span></p>
        {on ? (
          <>
            <p>Asistan emin olduğu cevabı <strong>{Math.round(s.auto_send.delay_seconds / 60)} dakika</strong> bekleyip müşteriye gönderir. Bu sürede <em>Giden mailler</em> sayfasından iptal edebilirsiniz.</p>
            <p>Emin olamadığı mailleri (şikayet, katalogda olmayan ürün, ek dosya vb.) göndermez; size bırakır.</p>
          </>
        ) : <p>Asistan hiçbir cevabı kendiliğinden göndermez; hepsi <em>Giden mailler</em> sayfasında sizin onayınızı bekler.</p>}
      </div>
      <h2>Nasıl değiştirilir?</h2>
      <div className="card">
        <p>Bu ayar panelden değil, sunucunun ortam değişkeninden gelir (yanlışlıkla açılıp kapanmasın diye):</p>
        <p><code>POSTA_OTOMATIK_GONDERIM=0</code> kapatır, <code>=1</code> açar. Docker kurulumunda <code>.env</code> dosyasını düzenleyip çalıştırıcıyı yeniden başlatın.</p>
        <p className="help">{s.auto_send.note}.</p>
        <Notice kind="info" title="İlk denemede öneri">Önce kendi adresinize deneme maili atın; cevap kendinize gelsin. Doğru çalıştığını gördükten sonra gerçek müşterilere açın.</Notice>
      </div>
    </>
  );
}
