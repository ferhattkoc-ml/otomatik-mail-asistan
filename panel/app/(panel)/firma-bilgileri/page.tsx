"use client";

import { useEffect, useState } from "react";
import { Loading, Notice, PageHead } from "@/components/ui";
import { api, ApiError, send, Unauthorized } from "@/lib/api";

type Topic = { id: string; question: string; answer: string; custom: boolean; hint: string };
type Sugg = { id: string; question: string; count: number };
type Learn = { days: number; total: number; suggestions: Sugg[]; missed: Sugg[]; unmatched: number; expired: number };
type View = { topics: Topic[]; max_answer: number; max_question: number };

// Hazır sorulara eklenebilecek örnekler; cevabı yöneticiye aittir (fiyat/söz içermemeli).
const EXAMPLES = [
  "Numune gönderiyor musunuz?", "Minimum sipariş adediniz var mı?", "Ürünlerinizin garantisi var mı?",
  "Özel ölçü ya da özel üretim yapıyor musunuz?", "Toptan satış yapıyor musunuz?", "Fatura kesiyor musunuz?",
  "Yurt dışına gönderim yapıyor musunuz?", "Teknik çizim ya da katalog gönderebilir misiniz?",
];

export default function CompanyInfo() {
  const [view, setView] = useState<View | null>(null);
  const [topics, setTopics] = useState<Topic[]>([]);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const [learn, setLearn] = useState<Learn | null>(null);
  const [newQ, setNewQ] = useState("");
  const [adding, setAdding] = useState(false);
  const [open, setOpen] = useState<Set<string>>(new Set());
  const [focusIdx, setFocusIdx] = useState<number | null>(null);

  useEffect(() => {
    api<View>("/api/company-info").then((v) => { setView(v); setTopics(v.topics); })
      .catch((e) => { if (e instanceof Unauthorized) window.location.href = "/login"; else setError("Firma bilgileri alınamadı."); });
  }, []);

  useEffect(() => { api<Learn>("/api/company-info/suggestions?days=30").then(setLearn).catch(() => setLearn(null)); }, []);

  if (!view) return error ? <Notice kind="error">{error}</Notice> : <Loading />;

  const taken = new Set(topics.map((t) => t.question.trim().toLowerCase()));
  const examples = EXAMPLES.filter((q) => !taken.has(q.toLowerCase())).slice(0, 5);
  function addTopic(question: string) {
    setMessage("");
    setTopics((cur) => { setFocusIdx(cur.length); return [...cur, { id: "", question, answer: "", custom: true, hint: "" }]; });
    setNewQ(""); setAdding(false);
  }
  const card = (t: Topic, i: number) => {
    const key = t.id || `new-${i}`;
    const isOpen = open.has(key) || (t.custom && !t.id);  // yeni eklenen soru açık başlar
    const toggle = () => setOpen((cur) => { const n = new Set(cur); if (n.has(key)) n.delete(key); else n.add(key); return n; });
    const preview = t.answer.replace(/\s+/g, " ").trim();
    return (
      <div className={`topic ${isOpen ? "open" : ""}`} key={key}>
        <div className="topic-head">
          {t.custom && isOpen ? (
            <input aria-label="Soru" value={t.question} maxLength={view.max_question} onChange={(e) => edit(i, { question: e.target.value })} style={{ fontWeight: 600 }} />
          ) : (
            <button type="button" className="topic-toggle" aria-expanded={isOpen} onClick={toggle}>
              <span className="topic-q">{t.question}</span>
              {!isOpen && <span className="topic-preview">{preview || "Cevap yazılmadı"}</span>}
            </button>
          )}
          <span className={`badge ${t.answer.trim() ? "ok" : ""}`}>{t.answer.trim() ? "Cevaplanıyor" : "Boş"}</span>
          {t.id && <button type="button" className="small" onClick={toggle}>{isOpen ? "Kapat" : "Düzenle"}</button>}
        </div>
        {isOpen && (
          <div className="topic-body">
            <label htmlFor={`a-${i}`} className="sr-only">Cevap</label>
            <textarea id={`a-${i}`} rows={4} value={t.answer} maxLength={view.max_answer} onChange={(e) => edit(i, { answer: e.target.value })}
              ref={(el) => { if (el && focusIdx === i) { el.focus(); el.scrollIntoView({ block: "center", behavior: "smooth" }); setFocusIdx(null); } }}
              placeholder={t.hint || "Müşteriye gidecek cevabı yazın."} />
            <div className="topic-foot"><span className="help" style={{ margin: 0 }}>{t.answer.length} / {view.max_answer}</span>
              {t.custom && <button type="button" className="small" onClick={() => setTopics((cur) => cur.filter((_, j) => j !== i))}>Bu soruyu sil</button>}</div>
          </div>
        )}
      </div>
    );
  };
  const answered = topics.filter((t) => t.answer.trim()).length;
  const edit = (i: number, patch: Partial<Topic>) => { setMessage(""); setTopics((cur) => cur.map((t, j) => (j === i ? { ...t, ...patch } : t))); };

  async function save() {
    setBusy(true); setError(""); setMessage("");
    try {
      const v = await send<View>("PUT", "/api/company-info", { topics: topics.map(({ id, question, answer }) => ({ id, question, answer })) });
      setView(v); setTopics(v.topics);
      setMessage("Kaydedildi. Asistan bir sonraki turda yeni cevapları kullanır.");
    } catch (e) {
      setError(e instanceof ApiError && e.detail ? e.detail : "Kaydedilemedi.");
    }
    setBusy(false);
  }

  return (
    <>
      <PageHead title="Firma bilgileri"
        lead="Müşterilerin ürün dışında sık sorduğu soruların cevabını bir kez yazın; asistan sorulunca aynen gönderir. Cevabı boş soru cevaplanmaz, mail size düşer." />
      {message && <Notice kind="ok">{message}</Notice>}
      {error && <Notice kind="error">{error}</Notice>}
      {learn && (learn.suggestions.length > 0 || learn.missed.length > 0) && (
        <Notice kind="info">
          {learn.suggestions.length > 0 && <>
            <strong>Son {learn.days} günde size kalan genel sorulardan şu konuların cevabı boş:</strong>
            <ul style={{ margin: "6px 0" }}>{learn.suggestions.map((x) => <li key={x.id}>{x.question} ({x.count} mail)</li>)}</ul>
            Cevabını yazarsanız asistan bu soruları kendisi cevaplar. Bu yalnız bir sayımdır; yazıp yazmamak size kalmış.
          </>}
          {learn.missed.length > 0 && <p style={{ margin: "8px 0 0" }}>
            Cevabı yazılı olduğu halde asistanın seçmeyip size bıraktığı konular: {learn.missed.map((x) => `${x.question} (${x.count})`).join(", ")}. Sorunun ifadesini müşterilerin yazdığı gibi sadeleştirmek yardımcı olabilir.
          </p>}
        </Notice>
      )}
      <div className="actions" style={{ marginTop: 0 }}>
        <button type="button" className="primary" aria-expanded={adding} onClick={() => setAdding(!adding)} disabled={topics.length >= 30}>{adding ? "Eklemeyi kapat" : "+ Soru ekle"}</button>
        <span className="help" style={{ margin: 0 }}>{answered} / {topics.length} cevaplı · fiyat, indirim ya da söz yazmayın{topics.length >= 30 ? " · en fazla 30 soru" : ""}</span>
      </div>
      {adding && (
      <div className="card" style={{ maxWidth: 720, marginBottom: 20 }}>
        <form onSubmit={(e) => { e.preventDefault(); if (newQ.trim()) addTopic(newQ.trim()); }} style={{ display: "flex", gap: 12, alignItems: "flex-end", flexWrap: "wrap" }}>
          <div className="field" style={{ flex: "1 1 280px", margin: 0 }}>
            <label htmlFor="newq">Yeni soru</label>
            <input id="newq" autoFocus value={newQ} maxLength={view.max_question} onChange={(e) => setNewQ(e.target.value)} placeholder="Müşterinin soracağı gibi yazın, ör. Numune veriyor musunuz?" disabled={topics.length >= 30} />
          </div>
          <button type="submit" disabled={!newQ.trim() || topics.length >= 30}>Soruyu ekle</button>
        </form>
        {examples.length > 0 && (
          <div style={{ marginTop: 14 }}>
            <p className="help" style={{ margin: "0 0 8px" }}>Örnekler (tıklayınca eklenir):</p>
            <div className="chiprow">{examples.map((q) => <button key={q} type="button" className="chip" onClick={() => addTopic(q)}>+ {q}</button>)}</div>
          </div>
        )}
        {topics.length >= 30 && <p className="help">En fazla 30 soru eklenebilir.</p>}
      </div>

      )}
      <h2>Hazır sorular</h2>
      {topics.map((t, i) => t.custom ? null : card(t, i))}

      <h2 id="kendi">Kendi sorularınız <span className="badge">isteğe bağlı</span></h2>
      <p className="help" style={{ marginTop: -4 }}>Hazır listede olmayan konular için. Eklemek zorunlu değildir.</p>
      {topics.map((t, i) => t.custom ? card(t, i) : null)}
      {topics.some((t) => t.custom) || <p className="muted" style={{ margin: "0 0 12px" }}>Henüz kendi sorunuz yok.</p>}

      <div className="actions savebar">
        <button type="button" className="primary" disabled={busy} onClick={save}>{busy ? "Kaydediliyor…" : "Kaydet"}</button>
        <span className="help" style={{ margin: 0 }}>Kaydedene kadar değişiklikler geçerli olmaz.</span>
      </div>
    </>
  );
}
