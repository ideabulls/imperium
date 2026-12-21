"use client";

import { useCallback, useEffect, useState } from "react";
import { Icon } from "./icons";

export type ThemeChoice = "light" | "dark" | "system";
const KEY = "imperium.theme";

// Runs in <head> before paint. Kept tiny and dependency-free.
export const THEME_SCRIPT = `(function(){try{var c=localStorage.getItem("${KEY}")||"system";var d=c==="dark"||(c==="system"&&window.matchMedia("(prefers-color-scheme: dark)").matches);document.documentElement.classList.toggle("dark",d);}catch(e){}})();`;

function apply(choice: ThemeChoice) {
  const dark = choice === "dark" || (choice === "system" && window.matchMedia("(prefers-color-scheme: dark)").matches);
  document.documentElement.classList.toggle("dark", dark);
}

// The theme choice is saved on this device only.
export function useTheme() {
  const [choice, setChoice] = useState<ThemeChoice>("system");
  useEffect(() => {
    const saved = (localStorage.getItem(KEY) as ThemeChoice | null) ?? "system";
    setChoice(saved);
    const mq = window.matchMedia("(prefers-color-scheme: dark)");
    const onChange = () => {
      if ((localStorage.getItem(KEY) ?? "system") === "system") apply("system");
    };
    mq.addEventListener("change", onChange);
    return () => mq.removeEventListener("change", onChange);
  }, []);
  const set = useCallback((c: ThemeChoice) => {
    localStorage.setItem(KEY, c);
    setChoice(c);
    apply(c);
  }, []);
  return { choice, set };
}

const OPTIONS: [ThemeChoice, string, "sun" | "moon" | "monitor"][] = [
  ["light", "Light", "sun"],
  ["dark", "Dark", "moon"],
  ["system", "System", "monitor"],
];

export function ThemeSwitch({ compact = false }: { compact?: boolean }) {
  const { choice, set } = useTheme();
  return (
    <div role="radiogroup" aria-label="Theme" className="flex rounded-lg bg-white/5 p-0.5 ring-1 ring-white/10">
      {OPTIONS.map(([c, label, icon]) => (
        <button
          key={c}
          role="radio"
          aria-checked={choice === c}
          title={label}
          onClick={() => set(c)}
          className={`flex flex-1 items-center justify-center gap-1.5 rounded-md px-2 py-1.5 text-xs font-medium transition-colors ${
            choice === c ? "bg-white/15 text-white shadow-sm" : "text-white/60 hover:text-white"
          }`}
        >
          <Icon name={icon} size={14} />
          {compact ? <span className="sr-only">{label}</span> : label}
        </button>
      ))}
    </div>
  );
}
