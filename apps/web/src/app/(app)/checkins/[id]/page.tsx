"use client";

import { useParams } from "next/navigation";
import { useEffect, useState } from "react";
import { ErrorNote } from "@/components/form";
import { Card, PageTitle } from "@/components/ui";
import { api } from "@/lib/api";

type Detail = {
  full_name: string;
  day: string;
  status: string;
  late: boolean;
  late_reason: string | null;
  items: { id: string; hat_name: string | null; kind: string; prompt: string; answer: { value: unknown } | null }[];
  pulse: { moved: string | null; blocked: string | null } | null;
};

export default function CheckinDetail() {
  const { id } = useParams<{ id: string }>();
  const [d, setD] = useState<Detail | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    api.get<Detail>(`/checkins/${id}`).then(setD).catch((e: Error) => setError(e.message));
  }, [id]);
  if (!d) return <ErrorNote message={error} />;
  return (
    <>
      <PageTitle sub={`${d.day} · ${d.status}${d.late ? " (late)" : ""}`}>{d.full_name}&apos;s check-in</PageTitle>
      {d.late_reason ? (
        <div className="mb-4">
          <Card title="Why it was late"><p className="whitespace-pre-line text-sm">{d.late_reason}</p></Card>
        </div>
      ) : null}
      <Card title="Answers">
        <ul className="divide-y divide-line text-sm">
          {d.items.map((i) => (
            <li key={i.id} className="py-2">
              <p className="text-xs uppercase tracking-wide text-muted">{i.hat_name ?? i.kind.replace("_", " ")}</p>
              <p className="font-medium">{i.prompt}</p>
              <p className={i.answer ? "" : "text-muted"}>{i.answer ? String(i.answer.value) : "Not answered"}</p>
            </li>
          ))}
        </ul>
      </Card>
      {d.pulse ? (
        <div className="mt-4">
          <Card title="End-of-day pulse">
            <p className="text-sm"><span className="font-medium">Moved:</span> {d.pulse.moved ?? "—"}</p>
            <p className="text-sm"><span className="font-medium">Blocked:</span> {d.pulse.blocked ?? "—"}</p>
          </Card>
        </div>
      ) : null}
    </>
  );
}
