"use client";

import { useState } from "react";
import { Button, ErrorNote, inputClass } from "@/components/form";
import { Icon } from "@/components/icons";
import { Badge } from "@/components/ui";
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

const field = `${inputClass} w-full text-sm`;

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
        <li key={f.id} className="flex flex-wrap items-center gap-2 rounded-xl border border-line/80 bg-raised/40 px-3 py-2.5 text-sm">
          <Icon name="archive" size={16} className="text-muted" />
          {f.status === "pending" ? (
            <span className="font-medium">{f.file_name}</span>
          ) : (
            <button type="button" className="font-medium text-brand underline decoration-brand/30 underline-offset-2 hover:decoration-brand" onClick={() => void open(f.id)}>
              {f.file_name}
            </button>
          )}
          <span className="text-muted">{size(f.size_bytes)}{f.status === "archived" ? " · in Google Drive" : ""}</span>
          {f.status === "pending" ? (
            <>
              <Badge tone="warn">Upload not finished</Badge>
              <button
                type="button"
                className="text-xs text-brand underline decoration-brand/30 underline-offset-2 hover:decoration-brand"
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

export function Attach({ day, onAdded, taskId }: { day: string; onAdded: () => void; taskId?: string }) {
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
      await uploadFile(day, file, note.trim(), taskId);
      setFile(null);
      setNote("");
      onAdded();
    } catch (e) {
      setError((e as Error).message);
    }
    setBusy(false);
  }
  return (
    <div className="flex flex-col gap-2 rounded-xl border border-dashed border-line bg-raised/30 p-4">
      <span className="flex items-center gap-2 text-sm font-medium text-ink"><Icon name="upload" size={16} className="text-muted" />Attach a file (only if needed)</span>
      <input type="file" onChange={(e) => setFile(e.target.files?.[0] ?? null)} className="text-sm text-muted file:mr-3 file:rounded-lg file:border-0 file:bg-brand/10 file:px-3 file:py-2 file:text-sm file:font-semibold file:text-brand hover:file:bg-brand/15" />
      {file ? (
        <>
          <input aria-label="What is this file?"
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
        Any file type, up to {MAX_MB} MB each. Bimad, and the colleagues who archive files each month, can open attachments. {taskId ? "The file also appears in today's Daily Log." : "Your log text stays private to you and Bimad."}
      </span>
    </div>
  );
}

export function Outcomes({ log }: { log: DailyLog }) {
  if (!log.outcomes.length && !log.founder_reply && !BLOCKER_LABEL[log.blocker_status]) return null;
  return (
    <div className="flex flex-col gap-1 rounded-xl border border-line/70 bg-raised/60 p-3 text-sm">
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
    <section className="relative overflow-hidden rounded-2xl border border-line/80 bg-surface/95 p-4 shadow-card md:p-5">
      <h2 className="mb-1 flex items-center gap-2.5 font-display text-[15px] font-semibold text-ink">
        <span className="inline-flex h-7 w-7 items-center justify-center rounded-lg bg-brand/10 text-brand"><Icon name="notebook" size={16} /></span>
        {title}
      </h2>
      <p className="mb-4 text-sm text-muted">
        {dayLabel(slot.day)}
        {status && slot.log?.status !== "missed" ? ` · written ${status.toLowerCase()}` : ""}
      </p>
      {!slot.editable ? (
        <p className="text-sm text-muted">{slot.reason}</p>
      ) : (
        <form className="flex flex-col gap-4" onSubmit={save}>
          {PROMPTS.map((p) => (
            <label key={p.key} className="flex flex-col gap-1.5">
              <span className="text-sm font-semibold text-ink">{p.label}{p.required ? "" : <span className="font-normal text-muted"> (optional)</span>}</span>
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
              <legend className="mb-1.5 text-sm font-semibold text-ink">Tasks this log is about <span className="font-normal text-muted">(optional)</span></legend>
              {tasks.map((t) => (
                <label key={t.id} className="flex min-h-10 items-center gap-2.5 rounded-lg px-2 text-sm hover:bg-raised">
                  <input
                    type="checkbox"
                    className="h-4 w-4 accent-[var(--brand)]"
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
          <Button type="submit" className="h-12 text-[15px]" disabled={busy}>{busy ? "Saving…" : log ? "Save changes" : "Submit Daily Log"}</Button>
          {saved ? <span className="animate-pop flex items-center gap-2 text-sm font-medium text-ok"><Icon name="check" size={16} strokeWidth={2.5} />Saved. You can edit it until 23:59 today.</span> : null}
        </form>
      )}
      {slot.log ? <div className="mt-3"><Outcomes log={slot.log} /></div> : null}
    </section>
  );
}
