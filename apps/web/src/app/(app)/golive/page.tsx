"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { Button, ErrorNote } from "@/components/form";
import { Card, Loading, PageTitle } from "@/components/ui";
import { api } from "@/lib/api";
import { fmtDay } from "@/lib/tasks";

type Check = { key: string; label: string; ok: boolean; detail: string; must: boolean };
type Readiness = { ready: boolean; checks: Check[]; go_live: string };

const FIX: Record<string, string> = {
  staff: "/people", passwords: "/people", coordinator: "/people", curator: "/people", areas: "/responsibilities",
  questions: "/responsibilities", holidays: "/import", objectives: "/objectives", tasks: "/import", knowledge: "/brain",
};

export default function GoLivePage() {
  const [r, setR] = useState<Readiness | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => { api.get<Readiness>("/readiness").then(setR).catch((e: Error) => setError(e.message)); }, []);

  async function exportAll() {
    setBusy(true); setError(null);
    try {
      const res = await fetch("/api/proxy/export");
      if (!res.ok) throw new Error("Export failed");
      const url = URL.createObjectURL(await res.blob());
      const a = document.createElement("a");
      a.href = url;
      a.download = `imperium-export-${new Date().toISOString().slice(0, 10)}.json`;
      a.click();
      URL.revokeObjectURL(url);
    } catch (e) { setError((e as Error).message); }
    setBusy(false);
  }

  const row = (c: Check) => (
    <li key={c.key} className="flex items-start gap-3 py-2 text-sm">
      <span className={`mt-0.5 font-bold ${c.ok ? "text-ok" : c.must ? "text-risk" : "text-warn"}`}>{c.ok ? "✓" : c.must ? "✗" : "!"}</span>
      <div className="flex-1">
        <p className="font-medium">{c.label}</p>
        <p className="text-muted">{c.detail}</p>
      </div>
      {!c.ok && FIX[c.key] ? <Link href={FIX[c.key]} className="text-xs text-brand underline decoration-brand/30 underline-offset-2 hover:decoration-brand">Fix</Link> : null}
    </li>
  );

  return (
    <>
      <PageTitle sub={r ? `Go-live ${fmtDay(r.go_live)}` : undefined}>Go-live</PageTitle>
      <ErrorNote message={error} />
      {!r ? <Loading /> : (
        <div className="flex flex-col gap-4">
          <div className={`rounded-xl p-4 ${r.ready ? "bg-ok/10 text-ok" : "bg-warn/15 text-warn"}`}>
            <p className="font-semibold">{r.ready ? "Ready to go live." : `${r.checks.filter((c) => c.must && !c.ok).length} must-have item(s) left.`}</p>
          </div>
          <Card title="Must have"><ul className="divide-y divide-line">{r.checks.filter((c) => c.must).map(row)}</ul></Card>
          <Card title="Good to have"><ul className="divide-y divide-line">{r.checks.filter((c) => !c.must).map(row)}</ul></Card>
          <DemoCard onChange={() => api.get<Readiness>("/readiness").then(setR).catch(() => null)} />
          <Card title="Backup">
            <p className="mb-2 text-sm text-muted">Download everything Imperium holds as one file. Imperium reminds you every Sunday.</p>
            <Button variant="plain" disabled={busy} onClick={exportAll}>{busy ? "Preparing…" : "Download full export"}</Button>
          </Card>
        </div>
      )}
    </>
  );
}

function DemoCard({ onChange }: { onChange: () => void }) {
  const [n, setN] = useState<number | null>(null);
  const [sure, setSure] = useState(false);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const load = () => api.get<{ records: number }>("/demo").then((x) => setN(x.records)).catch((e: Error) => setError(e.message));
  useEffect(() => { load(); }, []);
  async function act(path: string) {
    setBusy(true); setError(null); setMsg(null);
    try {
      const r = await api.post<{ records?: number; removed?: number }>(path);
      setMsg(r.records !== undefined ? `Loaded ${r.records} demo records. They all start with [Demo].` : `Removed ${r.removed} demo records.`);
      setSure(false);
      load();
      onChange();
    } catch (e) { setError((e as Error).message); }
    setBusy(false);
  }
  return (
    <Card title="Training demo data">
      <p className="mb-2 text-sm text-muted">
        Sample objectives, tasks in every state, a client meeting, decisions, Hub posts, knowledge and two Queue items, using your real staff accounts.
        Everything starts with [Demo]. Remove it before go-live; real records stay untouched.
      </p>
      <ErrorNote message={error} />
      {msg ? <p className="mb-2 text-sm text-ok">{msg}</p> : null}
      {n === null ? null : n === 0 ? (
        <Button variant="plain" disabled={busy} onClick={() => act("/demo/load")}>{busy ? "Loading…" : "Load demo data"}</Button>
      ) : sure ? (
        <div className="flex gap-2">
          <Button variant="danger" disabled={busy} onClick={() => act("/demo/clear")}>{busy ? "Removing…" : `Yes, remove ${n} demo records`}</Button>
          <Button variant="plain" onClick={() => setSure(false)}>Cancel</Button>
        </div>
      ) : (
        <Button variant="plain" onClick={() => setSure(true)}>Remove demo data ({n} records)</Button>
      )}
    </Card>
  );
}
