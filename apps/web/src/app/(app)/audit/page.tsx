"use client";

import { useEffect, useState } from "react";
import { ErrorNote } from "@/components/form";
import { Card, PageTitle } from "@/components/ui";
import { api } from "@/lib/api";

type Event = {
  seq: number;
  occurred_at: string;
  actor_type: string;
  actor_name: string | null;
  action: string;
  record_type: string;
  after: Record<string, unknown> | null;
};
type Page = { items: Event[]; next_before_seq: number | null; chain_ok: boolean | null };

export default function Audit() {
  const [page, setPage] = useState<Page | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.get<Page>("/audit?limit=100&verify=true").then(setPage).catch((e: Error) => setError(e.message));
  }, []);

  return (
    <>
      <PageTitle sub="Every change, in order. Entries cannot be edited or deleted.">Audit log</PageTitle>
      <ErrorNote message={error} />
      {page ? (
        <Card title={page.chain_ok ? "Chain intact" : "Chain check failed"}>
          <ul className="divide-y divide-line text-sm">
            {page.items.map((e) => (
              <li key={e.seq} className="py-2">
                <span className="text-muted">
                  {new Date(e.occurred_at).toLocaleString("en-GB", { timeZone: "Africa/Lagos" })}
                </span>{" "}
                <span className="font-medium">{e.actor_name ?? e.actor_type}</span> · {e.action}
              </li>
            ))}
          </ul>
        </Card>
      ) : null}
    </>
  );
}
