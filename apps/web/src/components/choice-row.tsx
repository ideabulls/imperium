"use client";

import { useId } from "react";

// One required choice, shown as a row of tappable options.
export function ChoiceRow({ legend, options, value, onChange }: { legend: string; options: [string, string][]; value: string | null; onChange: (v: string) => void }) {
  const name = useId();
  return (
    <fieldset>
      <legend className="mb-1.5 text-sm font-medium text-ink">{legend}</legend>
      <div className="flex flex-wrap gap-2">
        {options.map(([v, label]) => (
          <label key={v} className="flex min-h-10 cursor-pointer items-center gap-2 rounded-lg border border-line bg-surface px-3 text-sm text-ink transition-colors hover:border-brand/50 has-[:checked]:border-brand has-[:checked]:bg-brand/10 has-[:checked]:font-medium">
            <input type="radio" name={name} required value={v} checked={value === v} onChange={() => onChange(v)} className="accent-current" />
            {label}
          </label>
        ))}
      </div>
    </fieldset>
  );
}
