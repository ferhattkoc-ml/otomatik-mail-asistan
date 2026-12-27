"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { Empty, Loading, Notice, PageHead, Stat, Table } from "@/components/ui";
import { api, Counts, Me, OutboxRow, RequestRow, Unauthorized } from "@/lib/api";
import { loadSetup, Step } from "@/lib/setup";

type Today = { counts: Counts; requests: RequestRow[]; drafts: OutboxRow[]; setup: Step[] | null; perms: Record<string, string> | null };

export default function TodayPage() {
  const [data, setData] = useState<Today | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    (async () => {
      const me = await api<Me>("/api/me");
      const can = (a: string) => me.role !== "custom" || !!me.permissions?.[a];  // özel rolde yalnız izinli veriler çekilir
      const [counts, requests, drafts, setup] = await Promise.all([
        can("giden") ? api<Counts>("/api/queue") : Promise.resolve({ queued: 0, processing: 0, done: 0, failed: 0 } as Counts),
        can("talepler") ? api<RequestRow[]>("/api/requests?status=yeni") : Promise.resolve([] as RequestRow[]),
        can("giden") ? api<OutboxRow[]>("/api/outbox?kind=draft&status=pending") : Promise.resolve([] as OutboxRow[]),
        me.role === "admin" ? loadSetup().then((s) => s.steps).catch(() => null) : Promise.resolve(null),
      ]);
      setData({ counts, requests, drafts, setup, perms: me.role === "custom" ? me.permissions : null });
    })().catch((e) => {
      if (e instanceof Unauthorized) window.location.href = "/login";
      else setError("Veriler alınamadı. Sunucu çalışıyor mu?");
    });
  }, []);

  if (error) return <Notice kind="error" title="Sayfa yüklenemedi">{error}</Notice>;
  if (!data) return <Loading />;

  const { counts, requests, drafts, setup, perms } = data;
  if (perms && !perms.talepler && !perms.giden) {
    return (<><PageHead title="Bugün" lead="Hoş geldiniz." /><Empty title="Soldaki menüden devam edin">Rolünüze tanımlı alanlar menüde görünür.</Empty></>);
  }
  const left = setup?.filter((s) => !s.done).length ?? 0;
  const todo = requests.length + drafts.length + counts.failed;
  return (
    <>
      <PageHead title="Bugün" lead="Sizi bekleyen işlerin özeti. Sayılara tıklayarak ilgili listeye gidebilirsiniz." />

      {setup && left > 0 && (
        <Notice kind="warn" title={`Kurulumu tamamlayın (${setup.length - left}/${setup.length} adım bitti)`}>
          Asistanın mailleri cevaplayabilmesi için bazı adımlar eksik. <Link href="/baslarken">Başlarken sayfasına gidin →</Link>
        </Notice>
      )}

      <section className="cards" aria-label="Özet">
        <Stat label="Yeni müşteri talebi" value={requests.length} hint="henüz ele alınmadı" href="/talepler" tone={requests.length > 0 ? "accent" : undefined} />
        <Stat label="Onayınızı bekleyen cevap" value={drafts.length} hint="gönderilmeden önce sizin kararınız" href="/kuyruk" tone={drafts.length > 0 ? "accent" : undefined} />
        <Stat label="Gönderilemeyen cevap" value={counts.failed} hint="tekrar denemek gerekebilir" href="/kuyruk" alert={counts.failed > 0} />
        <Stat label="Bugüne kadar işlenen mail" value={counts.done} hint={counts.queued ? `${counts.queued} tanesi sırada` : "sırada bekleyen yok"} href="/istatistik" />
      </section>

      <h2>Yeni müşteri talepleri</h2>
      {requests.length === 0 ? (
        <Empty title={todo === 0 ? "Şu an yapılacak bir şey yok" : "Yeni talep yok"}>
          Yeni bir müşteri fiyat veya stok sorduğunda talep burada görünür.
        </Empty>
      ) : (
        <Table>
          <thead><tr><th>Müşteri</th><th>Ne istiyor</th><th>Tutar</th><th>Tarih</th></tr></thead>
          <tbody>
            {requests.map((r) => (
              <tr key={r.key}>
                <td><Link href={`/talepler/ayrinti?key=${encodeURIComponent(r.key)}`}>{r.contact.name || r.contact.email || "Adsız müşteri"}</Link></td>
                <td>{r.lines.length} ürün{r.notes.length > 0 && <> <span className="badge warn">inceleme gerekli</span></>}</td>
                <td>{r.grand_total ?? r.lines[0]?.total ?? <span className="hint">—</span>}</td>
                <td>{r.created}</td>
              </tr>
            ))}
          </tbody>
        </Table>
      )}
    </>
  );
}
