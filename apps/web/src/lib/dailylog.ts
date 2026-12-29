"use client";

import { api } from "@/lib/api";

export type LogFile = {
  id: string;
  user_id: string;
  full_name: string;
  day: string;
  file_name: string;
  note: string;
  content_type: string | null;
  size_bytes: number;
  status: "pending" | "stored" | "archived";
  uploaded_at: string | null;
  archived_at: string | null;
  drive_link: string | null;
};

export type Outcome = { kind: string; text: string; record_id: string | null; at: string };

export type DailyLog = {
  id: string;
  user_id: string;
  full_name: string;
  day: string;
  status: "on_time" | "late" | "missed";
  did: string | null;
  blocked: string | null;
  need: string | null;
  learned: string | null;
  notes: string | null;
  task_ids: string[];
  submitted_at: string | null;
  blocker_status: "none" | "open" | "picked_up" | "cleared";
  outcomes: Outcome[];
  founder_reply: string | null;
  founder_reply_at: string | null;
  sent_to_curator_at: string | null;
  editable: boolean;
  files: LogFile[];
};

export type Slot = { day: string; needed: boolean; reason: string | null; editable: boolean; log: DailyLog | null; files: LogFile[] };
export type TaskChoice = { id: string; number: number; title: string };
export type MyToday = { today: Slot; previous: Slot | null; opens: string; due: string; tasks: TaskChoice[] };

export const MAX_MB = 25;

export function dayLabel(day: string) {
  return new Date(day + "T12:00:00").toLocaleDateString("en-GB", { weekday: "long", day: "numeric", month: "long" });
}

export function size(bytes: number) {
  if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export const STATUS_LABEL: Record<string, string> = {
  on_time: "On time",
  late: "Late",
  missed: "Missed",
  pending: "Not yet",
  not_working: "Not working",
};

export const BLOCKER_LABEL: Record<string, string> = {
  open: "Blocker open",
  picked_up: "Blocker picked up",
  cleared: "Blocker cleared",
};

/** Upload straight to private storage with the signed link the API gives, then confirm. */
export async function uploadFile(day: string, file: File, note: string, taskId?: string): Promise<LogFile> {
  const start = await api.post<{ file: LogFile; upload_url: string }>(`/daily-log/${day}/files`, {
    file_name: file.name,
    note,
    content_type: file.type || null,
    size_bytes: file.size,
    task_id: taskId ?? null,
  });
  const form = new FormData();
  form.append("cacheControl", "3600");
  form.append("", file);
  let res: Response;
  try {
    res = await fetch(start.upload_url, { method: "PUT", body: form, headers: { "x-upsert": "false" } });
  } catch {
    await api.del(`/daily-log/files/${start.file.id}`).catch(() => null);
    throw new Error("The upload could not reach file storage. Check your connection and try again.");
  }
  if (!res.ok) {
    const detail = (await res.text().catch(() => "")).slice(0, 160);
    await api.del(`/daily-log/files/${start.file.id}`).catch(() => null);
    throw new Error(`File storage refused the upload (${res.status}). ${detail}`.trim());
  }
  return confirmFile(start.file.id);
}

export async function openFile(id: string) {
  const r = await api.get<{ url: string; archived: boolean }>(`/daily-log/files/${id}/download`);
  window.open(r.url, "_blank", "noopener");
}

export function confirmFile(id: string) {
  return api.post<LogFile>(`/daily-log/files/${id}/confirm`);
}
