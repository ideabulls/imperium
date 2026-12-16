"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { ErrorNote } from "@/components/form";
import { Card, Empty, PageTitle } from "@/components/ui";
import { api } from "@/lib/api";

type Row = { user_id: string; full_name: string; checkin_id: string | null; status: string; late: boolean; submitted_at: string | null; answered: number; questions: number };

const STATUS: Record<string, string> = { submitted: "Submitted", open: "Not yet", missed: "Missed", none: "No check-in (leave or not working)" };

export default function Radar() {
  const [rows, setRows] = useState<Row[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    api.get<Row[]>("/checkins/overview").then(setRows).catch((e: Error) => setError(e.message));
  }, []);
  const received = rows?.filter((r) => r.status === "submitted").length ?? 0;
  const expected = rows?.filter((r) => r.status !== "none").length ?? 0;
  return (
    <>
      <PageTitle sub="Where things stand. More panels arrive as each sprint lands.">Company Radar</PageTitle>
      <ErrorNote message={error} />
      <Card title={`Check-ins today · ${received} of ${expected} received`}>
        {!rows || rows.length === 0 ? <Empty>No staff accounts yet. Add them under People.</Empty> : (
          <ul className="divide-y divide-line text-sm">
            {rows.map((r) => (
              <li key={r.user_id} className="flex items-center justify-between py-2">
                <span className="font-medium">{r.full_name}</span>
                <span className={r.status === "submitted" ? "text-ok" : r.status === "missed" ? "text-risk" : "text-muted"}>
                  {STATUS[r.status]}{r.late ? " (late)" : ""}
                  {r.checkin_id && r.status !== "none" ? (
                    <> · <Link className="text-brand underline" href={`/checkins/${r.checkin_id}`}>{r.answered}/{r.questions} answers</Link></>
                  ) : null}
                </span>
              </li>
            ))}
          </ul>
        )}
      </Card>
    </>
  );
}
