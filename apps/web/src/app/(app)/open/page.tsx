"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect } from "react";
import { useMe } from "@/components/app-shell";
import { PageSkeleton } from "@/components/ui";
import { api, homeFor } from "@/lib/api";
import { alertHref, type Alert } from "@/lib/notifications";

// Where the phone app starts, and where a tapped alert lands: the page the
// alert is about, or the person's first screen.
function Open() {
  const me = useMe();
  const router = useRouter();
  const id = useSearchParams().get("alert");
  useEffect(() => {
    if (!me) return;
    if (!id) return router.replace(homeFor(me));
    api
      .get<Alert>(`/notifications/${encodeURIComponent(id)}`)
      .then((n) => {
        void api.post("/notifications/read", { ids: [n.id] }).catch(() => null);
        router.replace(alertHref(n, me.role === "founder") ?? homeFor(me));
      })
      .catch(() => router.replace(homeFor(me)));
  }, [me, id, router]);
  return <PageSkeleton />;
}

export default function OpenPage() {
  return (
    <Suspense fallback={<PageSkeleton />}>
      <Open />
    </Suspense>
  );
}
