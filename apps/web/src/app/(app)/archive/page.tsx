"use client";

import { zipSync } from "fflate";
import { useCallback, useEffect, useState } from "react";
import { Button, ErrorNote } from "@/components/form";
import { Card, Empty, PageTitle } from "@/components/ui";
import { api } from "@/lib/api";
import { type LogFile, size } from "@/lib/dailylog";

type Month = {
  month: string;
  archived: boolean;
  drive_link: string | null;
  archived_at: string | null;
  archived_by: string | null;
  files: LogFile[];
  total_bytes: number;
};
type ZipLink = { id: string; zip_path: string; url: string };

function lastMonth() {
  const d = new Date();
  d.setDate(1);
  d.setMonth(d.getMonth() - 1);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
}

export default function ArchivePage() {
  const [month, setMonth] = useState(lastMonth());
  const [m, setM] = useState<Month | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [progress, setProgress] = useState<string | null>(null);
  const [downloaded, setDownloaded] = useState(false);
  const [link, setLink] = useState("");
  const [confirming, setConfirming] = useState(false);

  const load = useCallback(() => {
    setError(null);
    api.get<Month>(`/daily-log/archive/month?month=${month}`).then(setM).catch((e: Error) => setError(e.message));
  }, [month]);
  useEffect(load, [load]);

  async function downloadZip() {
    setError(null);
    try {
      const links = await api.post<ZipLink[]>("/daily-log/archive/links", { month });
      const files: Record<string, Uint8Array> = {};
      for (const [i, l] of links.entries()) {
        setProgress(`Downloading ${i + 1} of ${links.length}…`);
        const res = await fetch(l.url);
        if (!res.ok) throw new Error(`Could not download ${l.zip_path}`);
        files[l.zip_path] = new Uint8Array(await res.arrayBuffer());
      }
      setProgress("Building the zip…");
      const zip = zipSync(files, { level: 0 });
      const blob = new Blob([zip as BlobPart], { type: "application/zip" });
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = `imperium-daily-log-files-${month}.zip`;
      a.click();
      URL.revokeObjectURL(a.href);
      setDownloaded(true);
    } catch (e) {
      setError((e as Error).message);
    }
    setProgress(null);
  }

  async function archive() {
    setError(null);
    try {
      setM(await api.post<Month>("/daily-log/archive", { month, drive_link: link.trim() }));
      setConfirming(false);
    } catch (e) {
      setError((e as Error).message);
    }
  }

  const stored = m?.files.filter((f) => f.status === "stored") ?? [];
  return (
    <>
      <PageTitle sub="Between the 1st and the 10th, move last month's Daily Log attachments to Google Drive.">File archive</PageTitle>
      <div className="flex flex-col gap-4">
        <ErrorNote message={error} />
        <label className="flex items-center gap-2 text-sm">
          Month
          <input type="month" value={month} onChange={(e) => { setMonth(e.target.value); setDownloaded(false); }}
            className="rounded-md border border-line bg-surface px-2 py-1 text-sm" />
        </label>
        {m?.archived ? (
          <Card title="Archived">
            <p className="text-sm">
              {m.files.length} files archived by {m.archived_by} on {new Date(m.archived_at ?? "").toLocaleDateString("en-GB")}.{" "}
              <a className="text-brand underline decoration-brand/30 underline-offset-2 hover:decoration-brand" href={m.drive_link ?? "#"} target="_blank" rel="noopener noreferrer">Open the Drive folder</a>
            </p>
          </Card>
        ) : m && stored.length ? (
          <Card title={`To archive · ${stored.length} files · ${size(m.total_bytes)}`}>
            <ol className="flex list-decimal flex-col gap-3 pl-5 text-sm">
              <li>
                <Button type="button" variant="plain" onClick={downloadZip} disabled={!!progress}>{progress ?? "Download all as one zip"}</Button>
                {downloaded ? <span className="ml-2 text-ok">Downloaded</span> : null}
              </li>
              <li>Upload the zip, or its folders, to the Afroshine archive folder in Google Drive.</li>
              <li className="flex flex-col gap-2">
                Paste the Google Drive folder link:
                <input aria-label="Google Drive folder link" className="rounded-md border border-line bg-surface px-3 py-2" value={link} onChange={(e) => setLink(e.target.value)}
                  placeholder="https://drive.google.com/drive/folders/…" />
              </li>
              <li className="flex flex-col gap-2">
                {!confirming ? (
                  <Button type="button" disabled={!link.startsWith("https://drive.google.com/")} onClick={() => setConfirming(true)}>Mark as archived</Button>
                ) : (
                  <div className="flex flex-col gap-2 rounded-md border border-risk p-3">
                    <span>Imperium will delete its own copy of these {stored.length} files. This cannot be undone. Each log keeps the file name, note and the Drive link. Is everything in Drive?</span>
                    <div className="flex gap-2">
                      <Button type="button" variant="danger" onClick={archive}>Yes, delete Imperium&apos;s copy</Button>
                      <Button type="button" variant="plain" onClick={() => setConfirming(false)}>Not yet</Button>
                    </div>
                  </div>
                )}
              </li>
            </ol>
          </Card>
        ) : (
          <Card title="Nothing to archive"><Empty>No Daily Log files were stored for this month.</Empty></Card>
        )}
        {m && m.files.length ? (
          <Card title="Files">
            <ul className="divide-y divide-line text-sm">
              {m.files.map((f) => (
                <li key={f.id} className="flex flex-col py-2">
                  <span className="font-medium">{f.file_name} <span className="font-normal text-muted">· {size(f.size_bytes)}</span></span>
                  <span className="text-muted">{f.full_name} · {f.day} · {f.note}</span>
                </li>
              ))}
            </ul>
          </Card>
        ) : null}
      </div>
    </>
  );
}
