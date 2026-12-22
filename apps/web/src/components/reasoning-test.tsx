"use client";

import { useCallback, useEffect, useState } from "react";
import { Button, ErrorNote } from "@/components/form";
import { AiTag, Badge, Card, Loading } from "@/components/ui";
import { api } from "@/lib/api";
import { fmtTime } from "@/lib/tasks";

type Case = { key: string; title: string; expect: string; passed: boolean; said: string[]; records: string[] };
type Test = { status: "none" | "running" | "ready" | "stopped"; reason: string | null; finished_at: string | null; cost_usd: number; total: number; cases: Case[] };

// Six invented cases, two of them traps, answered by Claude the way the daily note is written.
export function ReasoningTest() {
  const [test, setTest] = useState<Test | null>(null);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(() => {
    api.get<Test>("/strategy/test").then(setTest).catch((e: Error) => setError(e.message));
  }, []);
  useEffect(load, [load]);
  const running = test?.status === "running";
  useEffect(() => {
    if (!running) return;
    const t = setInterval(load, 5000);
    return () => clearInterval(t);
  }, [running, load]);
  async function run() {
    setError(null);
    try {
      setTest(await api.post<Test>("/strategy/test/run"));
    } catch (e) {
      setError((e as Error).message);
    }
  }
  if (!test) return error ? <ErrorNote message={error} /> : <Loading />;
  const right = test.cases.filter((c) => c.passed).length;
  return (
    <div className="flex flex-col gap-4">
      <p className="text-sm text-muted">
        Six invented situations show whether Imperium connects what belongs together. Two are traps, where it should connect nothing.
        The records are made up and never mix with yours.
      </p>
      <ErrorNote message={error} />
      <div className="flex flex-wrap items-center gap-3">
        <Button variant="ai" disabled={running} onClick={run}>{running ? "Running, about two minutes" : test.status === "none" ? "Run the six cases" : "Run them again"}</Button>
        {test.cases.length && !running ? <p className="text-sm text-ink"><b className="font-semibold">{right} of {test.total}</b> as expected{test.finished_at ? `, ${fmtTime(test.finished_at)}` : ""} · cost USD {test.cost_usd.toFixed(2)}</p> : null}
      </div>
      {test.status === "stopped" ? <p className="text-sm text-ink">Not every case was answered: {test.reason}.</p> : null}
      {test.cases.map((c) => (
        <Card key={c.key} title={c.title} icon="brain">
          <div className="flex flex-col gap-3 text-sm text-ink">
            <div><Badge tone={c.passed ? "ok" : "risk"}>{c.passed ? "As expected" : "Not as expected"}</Badge></div>
            <div>
              <p className="font-medium">What was reported</p>
              <ul className="mt-1 list-disc pl-5">{c.records.map((r) => <li key={r}>{r}</li>)}</ul>
            </div>
            <p><span className="font-medium">A good answer:</span> {c.expect}.</p>
            <div className="ai-edge rounded-xl border border-ai/20 bg-ai/[0.04] px-3.5 py-2.5">
              <AiTag status="answered" />
              <ul className="mt-2 flex flex-col gap-2 leading-relaxed">{c.said.map((s, n) => <li key={n}>{s}</li>)}</ul>
            </div>
          </div>
        </Card>
      ))}
    </div>
  );
}
