"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { Loading, Notice, PageHead } from "@/components/ui";
import { api, Unauthorized, Weekly } from "@/lib/api";

export default function StatsWeekly() {
  const [w, setW] = useState<Weekly | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    api<Weekly>("/api/measure/weekly").then(setW).catch((e) => { if (e instanceof Unauthorized) window.location.href = "/login"; else setError("Haftalık özet alınamadı."); });
  }, []);
  if (error) return <Notice kind="error">{error}</Notice>;
  if (!w) return <Loading />;
  return (
    <>
      <PageHead title="İstatistik: haftalık özet" lead="Geçen haftanın kısa özeti. İsterseniz her hafta bir bildirim adresine de gönderilir." />
      <section className="card" aria-label="Geçen haftanın özeti">
        <h2 style={{ marginTop: 0 }}>Geçen hafta ({w.start.slice(8)}.{w.start.slice(5, 7)} - {w.end.slice(8)}.{w.end.slice(5, 7)})</h2>
        <p style={{ whiteSpace: "pre-line", margin: 0 }}>{w.text.split("\n").slice(1).join("\n")}</p>
        <p className="help" style={{ marginBottom: 0 }}>
          {w.enabled ? "Bu özet her hafta bildirim adresinize de gönderilir." : <>İsterseniz bu özet her hafta Slack gibi bir yere (bildirim adresine) gönderilir: <Link href="/ayarlar/bildirim">Ayarlar, Bildirimler</Link>.</>}
          {w.last && <> Son gönderim: {w.last}</>}
        </p>
      </section>
    </>
  );
}
