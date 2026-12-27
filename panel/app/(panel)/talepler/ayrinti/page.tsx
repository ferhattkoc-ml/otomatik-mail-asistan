"use client";

import { useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { RequestDetail } from "@/components/RequestDetail";
import { Loading } from "@/components/ui";

function Detail() {
  return <RequestDetail reqKey={useSearchParams().get("key") ?? ""} />;
}

export default function RequestDetailPage() {
  return (
    <Suspense fallback={<Loading />}>
      <Detail />
    </Suspense>
  );
}
