"use client";

import Link from "next/link";
import { useState } from "react";

/** Logo: `panel/public/logo.png` (şeffaf zeminli, açık zemin için). Koyu kenar çubuğunda açık renkli bir kutuda durur; dosya yoksa harf işareti çıkar. */
export function Brand({ href = "/", name = "Posta Asistan" }: { href?: string; name?: string }) {
  const [none, setNone] = useState(false);
  return (
    <Link href={href} className="brand" aria-label={`${name} ana sayfa`}>
      {!none ? (
        // eslint-disable-next-line @next/next/no-img-element
        <img src="/logo.png" alt={name} onError={() => setNone(true)} />
      ) : (<><span className="mark" aria-hidden="true">P</span><span>{name}</span></>)}
    </Link>
  );
}
