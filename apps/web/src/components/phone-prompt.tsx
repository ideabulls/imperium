"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { alertsOn, isPhone, type PushStatus } from "@/lib/phone";
import { Icon } from "./icons";

const KEY = "imperium.phone.prompt";

// Shown on phones, on the first screen, until alerts are on or it is closed.
export function PhonePrompt({ userId }: { userId: string }) {
  const [show, setShow] = useState(false);
  useEffect(() => {
    if (!isPhone() || localStorage.getItem(KEY) === "closed") return;
    Promise.all([api.get<PushStatus>("/push"), alertsOn(userId)])
      .then(([s, on]) => setShow(s.configured && !on))
      .catch(() => null);
  }, [userId]);
  if (!show) return null;
  return (
    <div className="mb-5 flex items-center gap-3 rounded-xl border border-brand/25 bg-brand/10 px-4 py-3 text-sm text-ink">
      <Icon name="bell" size={18} className="text-brand" />
      <p className="min-w-0 flex-1">
        <Link href="/phone" className="font-semibold text-brand underline decoration-brand/30 underline-offset-2">
          Get Imperium&apos;s alerts on this phone
        </Link>
      </p>
      <button
        aria-label="Close"
        className="-m-2 p-3 text-muted hover:text-ink"
        onClick={() => {
          localStorage.setItem(KEY, "closed");
          setShow(false);
        }}
      >
        <Icon name="close" size={16} />
      </button>
    </div>
  );
}
