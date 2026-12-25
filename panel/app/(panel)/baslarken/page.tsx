"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { Loading, Notice, PageHead } from "@/components/ui";
import { Unauthorized } from "@/lib/api";
import { loadSetup, Step } from "@/lib/setup";

export default function GettingStarted() {
  const [steps, setSteps] = useState<Step[] | null>(null);
  const [auto, setAuto] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    loadSetup().then((s) => { setSteps(s.steps); setAuto(s.autoSend); })
      .catch((e) => { if (e instanceof Unauthorized) window.location.href = "/login"; else setError("Kurulum durumu alınamadı."); });
  }, []);

  if (error) return <Notice kind="error">{error}</Notice>;
  if (!steps) return <Loading />;
  const next = steps.find((s) => !s.done);
  const doneCount = steps.filter((s) => s.done).length;
  return (
    <>
      <PageHead title="Başlarken" lead="Asistanın müşteri maillerini cevaplamaya başlaması için birkaç adım. Sırayla gidin; biten adımların yanında tik görünür." />

      {!next ? (
        <Notice kind="ok" title="Kurulum tamam">Asistan çalışıyor. Denemek için bağladığınız adrese kendi adresinizden bir fiyat sorusu yazın; cevabı birkaç dakika içinde alırsınız.</Notice>
      ) : (
        <Notice kind="info" title={`${doneCount}/${steps.length} adım tamam`}>Sıradaki: <strong style={{ display: "inline" }}>{next.title}</strong></Notice>
      )}

      <ol className="steps">
        {steps.map((s, i) => (
          <li key={s.id} className={`step${s.done ? " done" : ""}${next?.id === s.id ? " current" : ""}`}>
            <div className="no" aria-hidden="true">{s.done ? "✓" : i + 1}</div>
            <div>
              <h3>{s.title} {s.done && <span className="badge ok">tamam</span>}</h3>
              <p>{s.why}</p>
              {s.detail && <p className="hint">{s.detail}</p>}
            </div>
            <div className="go"><Link href={s.href} className={`btn${next?.id === s.id ? " primary" : ""}`}>{s.done ? "Değiştir" : s.cta}</Link></div>
          </li>
        ))}
      </ol>

      <h2 id="calistir">Asistanı nasıl çalıştırırım?</h2>
      <div className="card">
        <p>Mailleri işleyen program panelden ayrıdır; bir kez başlatırsınız, sonra kendi kendine çalışır ve bu panelden ayarlarını okur.</p>
        <h3>Docker ile kurduysanız</h3>
        <p><code>docker compose --profile calistirici up -d</code></p>
        <h3>Elle kurduysanız</h3>
        <p><code>posta calistir --veritabani posta.db</code></p>
        <p className="help">Çalışınca soldaki durum &quot;Asistan çalışıyor&quot; olur. Durmuşsa kırmızı uyarı görürsünüz.</p>
      </div>

      <h2>Cevaplar nasıl gider?</h2>
      <div className="card">
        <ol style={{ margin: 0, paddingLeft: 20 }}>
          <li>Müşteri mail atar; asistan ne istediğini anlar.</li>
          <li>Fiyat ve stok bilgisini <strong>yalnız kataloğunuzdan</strong> bulur, uydurmaz.</li>
          <li>Emin olduğu cevabı 3 dakika bekleyip gönderir (bu sürede &quot;Giden mailler&quot; sayfasından iptal edebilirsiniz). Emin olamadığını size bırakır.</li>
        </ol>
        <p style={{ marginTop: 12 }} className="hint">
          Otomatik gönderim şu an <strong>{auto ? "açık" : "kapalı"}</strong>. <Link href="/ayarlar/gonderim">Ayrıntı ve nasıl değiştirileceği →</Link>
        </p>
      </div>
    </>
  );
}
