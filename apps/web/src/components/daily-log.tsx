"use client";

import { useState } from "react";
import { Button, ErrorNote } from "@/components/form";
import { api } from "@/lib/api";
import {
  BLOCKER_LABEL,
  type DailyLog,
  type LogFile,
  MAX_MB,
  type Slot,
  STATUS_LABEL,
  type TaskChoice,
  dayLabel,
  confirmFile,
  openFile,
  size,
  uploadFile,
} from "@/lib/dailylog";

const field = "w-full rounded-md border border-line bg-surface px-3 py-2 text-sm";

const PROMPTS: { key: "did" | "blocked" | "need" | "learned" | "notes"; label: string; hint: string; required: boolean }[] = [
  { key: "did", label: "What I got done today", hint: "e.g. Sent revised quote to Client X", required: true },
  { key: "blocked", label: "What blocked or slowed me", hint: "Write \"Nothing\" if nothing did", required: true },
  { key: "need", label: "What I need, and from whom", hint: "Optional", required: false },
  { key: "learned", label: "One thing I learned or noticed", hint: "e.g. The immigration office now wants originals", required: true },
  { key: "notes", label: "Anything else", hint: "Optional, free text", required: false },
];

export function FileList({ files, canRemove, onRemoved }: { files: LogFile[]; canRemove?: boolean; onRemoved?: () => void }) {
  const [error, setError] = useState<string | null>(null);
  if (!files.length) return null;
  async function open(id: string) {
    setError(null);
    try {
      await openFile(id);
    } catch (e) {
      setError((e as Error).message);
    }
  }
  return (
    <ul className="flex flex-col gap-1">
      {files.map((f) => (
        <li key={f.id} className="flex flex-wrap items-center gap-2 rounded-md border border-line px-3 py-2 text-sm">
          {f.status === "pending" ? (
            <span className="font-medium">{f.file_name}</span>
          ) : (
            <button type="button" className="font-medium text-brand underline" onClick={() => void open(f.id)}>
              {f.file_name}
            </button>
          )}
          <span className="text-muted">{size(f.size_bytes)}{f.status === "archived" ? " · in Google Drive" : ""}</span>
          {f.status === "pending" ? (
            <>
              <span className="text-warn">Upload not finished</span>
              <button
                type="button"
                className="text-xs text-brand underline"
                onClick={async () => {
                  setError(null);
                  try {
                    await confirmFile(f.id);
                    onRemoved?.();
                  } catch (e) {
                    setError((e as Error).message);
                  }
                }}
              >
                Retry
              </button>
            </>
          ) : null}
          <span className="basis-full text-muted">{f.note}</span>
          {canRemove && f.status !== "archived" ? (
            <button
              type="button"
              className="text-xs text-risk underline"
              onClick={async () => {
                await api.del(`/daily-log/files/${f.id}`);
                onRemoved?.();
              }}
            >
              Remove
            </button>
          ) : null}
        </li>
      ))}
      {error ? <li><ErrorNote message={error} /></li> : null}
    </ul>
  );
}

function Attach({ day, onAdded }: { day: string; onAdded: () => void }) {
  const [file, setFile] = useState<File | null>(null);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  async function add() {
    if (!file) return;
    if (file.size > MAX_MB * 1024 * 1024) {
      setError(`Files can be up to ${MAX_MB} MB. Share bigger files as a Google Drive link in your log.`);
      return;
    }
    if (note.trim().length < 3) {
      setError("Add a one-line note saying what the file is.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await uploadFile(day, file, note.trim());
      setFile(null);
      setNote("");
      onAdded();
    } catch (e) {
      setError((e as Error).message);
    }
    setBusy(false);
  }
  return (
    <div className="flex flex-col gap-2 rounded-md border border-dashed border-line p-3">
      <span className="text-sm font-medium">Attach a file (only if needed)</span>
      <input type="file" onChange={(e) => setFile(e.target.files?.[0] ?? null)} className="text-sm" />
      {file ? (
        <>
          <input
            className={field}
            value={note}
            maxLength={300}
            placeholder="What is this file? e.g. Quotation from Vendor X for the Jan event"
            onChange={(e) => setNote(e.target.value)}
          />
          <Button type="button" variant="plain" onClick={add} disabled={busy}>{busy ? "Uploading…" : "Upload file"}</Button>
        </>
      ) : null}
      <ErrorNote message={error} />
      <span className="text-xs text-muted">
        Any file type, up to {MAX_MB} MB each. Bimad, and the colleagues who archive files each month, can open attachments. Your log text stays private to you and Bimad.
      </span>
    </div>
  );
}

export function Outcomes({ log }: { log: DailyLog }) {
  if (!log.outcomes.length && !log.founder_reply && !BLOCKER_LABEL[log.blocker_status]) return null;
  return (
    <div className="flex flex-col gap-1 rounded-md bg-line/40 p-3 text-sm">
      {BLOCKER_LABEL[log.blocker_status] ? <span className="font-medium">{BLOCKER_LABEL[log.blocker_status]}</span> : null}
      {log.outcomes.map((o, i) => <span key={i}>{o.text}</span>)}
      {log.founder_reply ? <span><span className="font-medium">Bimad:</span> {log.founder_reply}</span> : null}
    </div>
  );
}

export function DailyLogForm({ slot, tasks, title, onSaved }: { slot: Slot; tasks: TaskChoice[]; title: string; onSaved: () => void }) {
  const log = slot.log && slot.log.status !== "missed" ? slot.log : null;
  const [values, setValues] = useState({
    did: log?.did ?? "",
    blocked: log?.blocked ?? "",
    need: log?.need ?? "",
    learned: log?.learned ?? "",
    notes: log?.notes ?? "",
  });
  const [taskIds, setTaskIds] = useState<string[]>(log?.task_ids ?? []);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);

  async function save(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await api.put(`/daily-log/${slot.day}`, {
        ...values,
        need: values.need.trim() || null,
        notes: values.notes.trim() || null,
        task_ids: taskIds,
      });
      setSaved(true);
      onSaved();
    } catch (err) {
      setError((err as Error).message);
    }
    setBusy(false);
  }

  const status = slot.log ? STATUS_LABEL[slot.log.status] : null;
  return (
    <section className="rounded-xl border border-line bg-surface p-4 shadow-sm">
      <h2 className="mb-1 text-sm font-semibold uppercase tracking-wide text-muted">{title}</h2>
      <p className="mb-3 text-sm text-muted">
        {dayLabel(slot.day)}
        {status && slot.log?.status !== "missed" ? ` · written ${status.toLowerCase()}` : ""}
      </p>
      {!slot.editable ? (
        <p className="text-sm text-muted">{slot.reason}</p>
      ) : (
        <form className="flex flex-col gap-3" onSubmit={save}>
          {PROMPTS.map((p) => (
            <label key={p.key} className="flex flex-col gap-1">
              <span className="text-sm font-medium">{p.label}{p.required ? "" : " (optional)"}</span>
              <textarea
                rows={p.key === "notes" ? 3 : 2}
                required={p.required}
                maxLength={p.key === "notes" ? 8000 : 4000}
                placeholder={p.hint}
                className={field}
                value={values[p.key]}
                onChange={(e) => { setValues({ ...values, [p.key]: e.target.value }); setSaved(false); }}
              />
            </label>
          ))}
          {tasks.length ? (
            <fieldset className="flex flex-col gap-1">
              <legend className="mb-1 text-sm font-medium">Tasks this log is about (optional)</legend>
              {tasks.map((t) => (
                <label key={t.id} className="flex items-center gap-2 text-sm">
                  <input
                    type="checkbox"
                    checked={taskIds.includes(t.id)}
                    onChange={(e) => setTaskIds(e.target.checked ? [...taskIds, t.id] : taskIds.filter((x) => x !== t.id))}
                  />
                  #{t.number} {t.title}
                </label>
              ))}
            </fieldset>
          ) : null}
          <FileList files={slot.files} canRemove onRemoved={onSaved} />
          <Attach day={slot.day} onAdded={onSaved} />
          <ErrorNote message={error} />
          <Button type="submit" disabled={busy}>{busy ? "Saving…" : log ? "Save changes" : "Submit Daily Log"}</Button>
          {saved ? <span className="text-sm text-ok">Saved. You can edit it until 23:59 today.</span> : null}
        </form>
      )}
      {slot.log ? <div className="mt-3"><Outcomes log={slot.log} /></div> : null}
    </section>
  );
}
