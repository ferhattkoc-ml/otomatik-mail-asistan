import Link from "next/link";
import { ReactNode } from "react";

/** Sayfa başlığı: kısa başlık + bir cümlelik "bu sayfa ne işe yarar". İsteğe bağlı geri bağlantısı. */
export function PageHead({ title, lead, back }: { title: string; lead?: ReactNode; back?: { href: string; label: string } }) {
  return (
    <header className="pagehead">
      {back && <Link href={back.href} className="crumb">← {back.label}</Link>}
      <h1>{title}</h1>
      {lead && <p className="lead">{lead}</p>}
    </header>
  );
}

export function Notice({ kind = "info", title, children }: { kind?: "info" | "ok" | "warn" | "error"; title?: string; children?: ReactNode }) {
  return (
    <div className={`notice ${kind}`} role={kind === "error" ? "alert" : "status"}>
      <div>{title && <strong className="nt">{title}</strong>}{children}</div>
    </div>
  );
}

export function Empty({ title, children }: { title: string; children?: ReactNode }) {
  return <div className="empty"><strong>{title}</strong>{children}</div>;
}

export function Loading() {
  return <p className="hint" role="status">Yükleniyor…</p>;
}

export function Field({ id, label, help, children }: { id: string; label: string; help?: ReactNode; children: ReactNode }) {
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      {children}
      {help && <p className="help">{help}</p>}
    </div>
  );
}

export function Stat({ label, value, hint, alert, href }: { label: string; value: ReactNode; hint?: string; alert?: boolean; href?: string }) {
  const body = (<><div className="label">{label}</div><div className="value">{value}</div>{hint && <div className="hint">{hint}</div>}</>);
  return href ? <Link href={href} className={`card${alert ? " alert" : ""}`}>{body}</Link> : <div className={`card${alert ? " alert" : ""}`}>{body}</div>;
}

export function Table({ children }: { children: ReactNode }) {
  return <div className="tablewrap"><table>{children}</table></div>;
}
