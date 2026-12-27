"use client";

import Link from "next/link";
import { ReactNode, useEffect, useRef } from "react";

/** Sayfa başlığı: kısa başlık + bir cümlelik "bu sayfa ne işe yarar". İsteğe bağlı geri bağlantısı. */
export function PageHead({ title, lead, back, actions }: { title: string; lead?: ReactNode; back?: { href: string; label: string }; actions?: ReactNode }) {
  return (
    <header className={`pagehead${actions ? " withactions" : ""}`}>
      <div className="pagehead-text">
        {back && <Link href={back.href} className="crumb">← {back.label}</Link>}
        <h1>{title}</h1>
        {lead && <p className="lead">{lead}</p>}
      </div>
      {actions && <div className="pagehead-actions">{actions}</div>}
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

export function Stat({ label, value, hint, alert, tone, href }: { label: string; value: ReactNode; hint?: string; alert?: boolean; tone?: "accent"; href?: string }) {
  const body = (<><div className="label">{label}</div><div className="value">{value}</div>{hint && <div className="hint">{hint}</div>}</>);
  return href ? <Link href={href} className={`card${alert ? " alert" : tone ? ` ${tone}` : ""}`}>{body}</Link> : <div className={`card${alert ? " alert" : tone ? ` ${tone}` : ""}`}>{body}</div>;
}

export function Table({ children, className }: { children: ReactNode; className?: string }) {
  return <div className="tablewrap"><table className={className}>{children}</table></div>;
}

/** Sağdan açılan ayrıntı paneli: liste yerinde kalır, ayrıntı yanda görünür. Esc, arka plana tıklama ya da "Kapat" ile kapanır. */
export function SidePanel({ title, subtitle, onClose, children }: { title: string; subtitle?: ReactNode; onClose: () => void; children: ReactNode }) {
  const closeRef = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    const previous = document.activeElement as HTMLElement | null;
    closeRef.current?.focus();
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    document.addEventListener("keydown", onKey);
    return () => { document.removeEventListener("keydown", onKey); previous?.focus?.(); };
  }, [onClose]);
  return (
    <div className="sidepanel-wrap">
      <div className="sidepanel-back" onClick={onClose} aria-hidden="true" />
      <aside className="sidepanel" role="dialog" aria-modal="true" aria-label={title}>
        <header className="sidepanel-head">
          <div><h2 style={{ margin: 0 }}>{title}</h2>{subtitle && <div className="hint">{subtitle}</div>}</div>
          <button ref={closeRef} className="small" onClick={onClose}>Kapat</button>
        </header>
        <div className="sidepanel-body">{children}</div>
      </aside>
    </div>
  );
}
