"use client";

import { ChoiceRow } from "@/components/choice-row";

// Asked whenever Bimad edits or rejects a draft, so repeated mistakes can be counted.
const MISTAKES: [string, string][] = [
  ["wrong_fact", "Wrong fact"],
  ["outdated_fact", "Outdated fact"],
  ["wrong_person", "Wrong person or area"],
  ["wrong_priority", "Wrong priority or timing"],
  ["not_useful", "Not useful"],
  ["wording", "Wording only"],
];

export type Correction = { mistake_type: string | null; repeats_mistake: boolean };
export const NO_CORRECTION: Correction = { mistake_type: null, repeats_mistake: false };

export function CorrectionFields({ value, onChange }: { value: Correction; onChange: (v: Correction) => void }) {
  return (
    <div className="flex flex-col gap-2">
      <ChoiceRow legend="What was wrong?" options={MISTAKES} value={value.mistake_type} onChange={(mistake_type) => onChange({ ...value, mistake_type })} />
      <label className="flex min-h-10 items-center gap-2 text-sm text-ink">
        <input type="checkbox" checked={value.repeats_mistake} onChange={(e) => onChange({ ...value, repeats_mistake: e.target.checked })} />
        Imperium has made this same mistake before
      </label>
    </div>
  );
}
