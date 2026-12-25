"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { api, Notices, Unauthorized } from "@/lib/api";

// Bildirim türüne göre ilgili ekran: talep/uzun bekleyen → talep ayrıntısı; taslak/başarısız → kuyruk; devir → talepler.
function target(kind: string, ref: string): string {
  if (kind === "request" || kind === "stale") return `/talepler/ayrinti?key=${encodeURIComponent(ref)}`;
  if (kind === "draft" || kind === "failed") return "/kuyruk";
  return `/talepler/ayrinti?key=${encodeURIComponent(ref)}`;
}

export default function NoticesPage() {
  const [data, setData] = useState<Notices | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    const load = () => api<Notices>("/api/notifications").then(setData).catch((e) => {
      if (e instanceof Unauthorized) window.location.href = "/login"; else setError("Bildirimler alınamadı.");
    });
    load();
    const t = setInterval(load, 30000);
    return () => clearInterval(t);
  }, []);

  if (!data) return error ? <p className="error" role="alert">{error}</p> : <p>Yükleniyor…</p>;
  return (
    <>
      <h1>Bildirimler</h1>
      <p className="hint">İnsan bekleyen işler. İş halledilince (talep durumu değişince, taslak onaylanınca) listeden kendiliğinden çıkar.</p>
      {data.items.length === 0 ? <p>Bekleyen iş yok.</p> : (
        <table>
          <thead><tr><th>Tür</th><th>Kayıt</th><th>Bekleme</th><th></th></tr></thead>
          <tbody>
            {data.items.map((i) => (
              <tr key={i.key}>
                <td><span className="badge">{i.label}</span></td>
                <td>{i.ref}</td>
                <td>{new Date(i.since * 1000).toLocaleString("tr-TR")}</td>
                <td><Link href={target(i.kind, i.ref)}>Aç</Link></td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </>
  );
}
