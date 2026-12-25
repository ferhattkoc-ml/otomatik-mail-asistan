"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { Empty, Loading, Notice, PageHead, Table } from "@/components/ui";
import { api, Notices, RequestRow, Unauthorized } from "@/lib/api";

// Her bildirim türü için: gidilecek sayfa ve "ne yapmalıyım" cümlesi.
const KINDS: Record<string, { to: (ref: string) => string; todo: string }> = {
  request: { to: (r) => `/talepler/ayrinti?key=${encodeURIComponent(r)}`, todo: "Müşteriyle ilgilenin, sonra talebin durumunu güncelleyin." },
  stale: { to: (r) => `/talepler/ayrinti?key=${encodeURIComponent(r)}`, todo: "Uzun süredir kimse ilgilenmedi. Ele alın veya kapatın." },
  handoff: { to: (r) => `/talepler/ayrinti?key=${encodeURIComponent(r)}`, todo: "Asistan bu konuşmayı size bıraktı; cevabı siz yazın." },
  draft: { to: () => "/kuyruk", todo: "Hazırlanan cevabı okuyup onaylayın veya silin." },
  failed: { to: () => "/kuyruk", todo: "Cevap gönderilemedi. Giden mailler sayfasından bakın." },
  worker: { to: () => "/baslarken#calistir", todo: "Asistan çalışmıyor; mailler işlenmiyor. Yeniden başlatın." },
  mailbox: { to: () => "/ayarlar/mail", todo: "Mail kutusuna bağlanılamıyor. Bilgileri kontrol edin." },
  catalog: { to: () => "/katalog", todo: "Katalog eşitlemesi sorun bildirdi. Katalog sayfasına bakın." },
};

export default function NoticesPage() {
  const [data, setData] = useState<Notices | null>(null);
  const [names, setNames] = useState<Record<string, string>>({});
  const [error, setError] = useState("");

  useEffect(() => {
    const load = () => api<Notices>("/api/notifications").then(setData).catch((e) => {
      if (e instanceof Unauthorized) window.location.href = "/login"; else setError("Bildirimler alınamadı.");
    });
    load();
    api<RequestRow[]>("/api/requests").then((rows) => setNames(Object.fromEntries(rows.map((r) => [r.key, r.contact.name || r.contact.email])))).catch(() => {});
    const t = setInterval(load, 30000);
    return () => clearInterval(t);
  }, []);

  if (!data) return error ? <Notice kind="error">{error}</Notice> : <Loading />;
  return (
    <>
      <PageHead title="Bildirimler" lead="İlgilenmeniz gereken işler. Siz halledince (talebin durumunu değiştirince, cevabı onaylayınca) listeden kendiliğinden çıkar." />
      {data.items.length === 0 ? <Empty title="Bekleyen iş yok">Her şey yolunda. Yeni bir şey olduğunda burada görünür.</Empty> : (
        <Table>
          <thead><tr><th>Ne oldu</th><th>Kim / ne</th><th>Ne yapmalıyım</th><th>Ne zamandır</th><th></th></tr></thead>
          <tbody>
            {data.items.map((i) => {
              const k = KINDS[i.kind];
              return (
                <tr key={i.key}>
                  <td><span className="badge warn">{i.label}</span></td>
                  <td>{names[i.ref] ?? (i.ref.startsWith("<") ? "Müşteri maili" : i.ref)}</td>
                  <td>{k?.todo ?? ""}</td>
                  <td>{new Date(i.since * 1000).toLocaleString("tr-TR", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" })}</td>
                  <td className="num"><Link className="btn small" href={k ? k.to(i.ref) : "/talepler"}>Aç</Link></td>
                </tr>
              );
            })}
          </tbody>
        </Table>
      )}
    </>
  );
}
