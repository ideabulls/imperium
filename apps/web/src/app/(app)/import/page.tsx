"use client";

import { useState } from "react";
import { useMe } from "@/components/app-shell";
import { Button, ErrorNote } from "@/components/form";
import { Card, PageTitle } from "@/components/ui";
import { api } from "@/lib/api";

type Kind = "objectives" | "tasks" | "knowledge" | "holidays" | "leave";
type Result = { kind: string; rows: number; errors: { row: number; message: string }[]; loaded: number; preview: Record<string, string | null>[] };

const SHEETS: { kind: Kind; label: string; who: "founder" | "coordinator" | "curator"; note: string }[] = [
  { kind: "objectives", label: "Objectives and key results", who: "founder", note: "One row per key result. Load this before tasks so tasks can name their objective." },
  { kind: "tasks", label: "Open tasks", who: "founder", note: "Work already in progress. Tasks with an owner go to that person to acknowledge." },
  { kind: "knowledge", label: "Knowledge", who: "curator", note: "Joy's sheet. Items arrive checked and wait for Bimad's approval." },
  { kind: "holidays", label: "Public holidays", who: "coordinator", note: "Queen's sheet. A date already there gets its name updated." },
  { kind: "leave", label: "Staff leave", who: "coordinator", note: "Queen's sheet. Kinds: annual, casual, sick, travel, field_day." },
];

async function download(path: string, name: string) {
  const res = await fetch(`/api/proxy${path}`);
  if (!res.ok) throw new Error("Download failed");
  const url = URL.createObjectURL(await res.blob());
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.click();
  URL.revokeObjectURL(url);
}

function Sheet({ kind, label, note }: { kind: Kind; label: string; note: string }) {
  const [csv, setCsv] = useState("");
  const [result, setResult] = useState<Result | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  async function send(commit: boolean) {
    setBusy(true); setError(null);
    try {
      const r = await api.post<Result>("/imports", { kind, csv, commit });
      setResult(r);
      if (commit && r.loaded) setCsv("");
    } catch (e) { setError((e as Error).message); }
    setBusy(false);
  }
  return (
    <Card title={label}>
      <p className="mb-2 text-sm text-muted">{note}</p>
      <div className="mb-2 flex flex-wrap gap-3 text-sm">
        <button className="text-brand underline decoration-brand/30 underline-offset-2 hover:decoration-brand" onClick={() => download(`/imports/templates/${kind}`, `imperium-${kind}-template.csv`).catch((e: Error) => setError(e.message))}>Download template</button>
        <label className="cursor-pointer text-brand underline decoration-brand/30 underline-offset-2 hover:decoration-brand">
          Choose CSV file
          <input type="file" accept=".csv,text/csv" className="hidden" onChange={async (e) => {
            const file = e.target.files?.[0];
            if (file) { setCsv(await file.text()); setResult(null); }
          }} />
        </label>
      </div>
      <textarea aria-label="Or paste the sheet here" value={csv} onChange={(e) => { setCsv(e.target.value); setResult(null); }} rows={5} placeholder="Or paste the sheet here (with its header row)" className="w-full rounded-md border border-line bg-surface px-3 py-2 font-mono text-xs" />
      <ErrorNote message={error} />
      {result ? (
        <div className="mt-2 text-sm">
          {result.loaded ? (
            <p className="font-medium text-ok">Loaded {result.loaded} row{result.loaded === 1 ? "" : "s"}.</p>
          ) : result.errors.length ? (
            <>
              <p className="font-medium text-risk">{result.errors.length} row{result.errors.length === 1 ? "" : "s"} to fix. Nothing was loaded.</p>
              <ul className="mt-1 list-disc pl-5 text-risk">{result.errors.map((e, i) => <li key={i}>Row {e.row}: {e.message}</li>)}</ul>
            </>
          ) : (
            <p className="font-medium text-ok">All {result.rows} rows look right. Press Load to save them.</p>
          )}
        </div>
      ) : null}
      <div className="mt-3 flex gap-2">
        <Button variant="plain" disabled={busy || !csv.trim()} onClick={() => send(false)}>Check</Button>
        <Button disabled={busy || !csv.trim() || !result || result.errors.length > 0 || result.loaded > 0} onClick={() => send(true)}>Load</Button>
      </div>
    </Card>
  );
}

export default function ImportPage() {
  const me = useMe();
  const can = (who: string) => me?.role === "founder" || (who === "coordinator" && !!me?.is_coordinator) || (who === "curator" && !!me?.is_knowledge_curator);
  const mine = SHEETS.filter((s) => can(s.who));
  return (
    <>
      <PageTitle sub="Fill a sheet in Excel or Google Sheets, save it as CSV, then check and load it here. People and areas are matched by name.">Import starting data</PageTitle>
      {mine.length === 0 ? (
        <Card title="Nothing to import"><p className="text-sm text-muted">Starting data is loaded by Bimad, Queen and Joy.</p></Card>
      ) : (
        <div className="flex flex-col gap-4">{mine.map((s) => <Sheet key={s.kind} kind={s.kind} label={s.label} note={s.note} />)}</div>
      )}
    </>
  );
}
