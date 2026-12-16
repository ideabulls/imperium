"use client";

export function Field(props: React.InputHTMLAttributes<HTMLInputElement> & { label: string; hint?: string }) {
  const { label, hint, id, ...rest } = props;
  return (
    <div className="flex flex-col gap-1">
      <label className="text-sm font-medium" htmlFor={id}>
        {label}
      </label>
      <input id={id} {...rest} className="rounded-md border border-line bg-surface px-3 py-2" />
      {hint ? <p className="text-xs text-muted">{hint}</p> : null}
    </div>
  );
}

export function Button(props: React.ButtonHTMLAttributes<HTMLButtonElement> & { variant?: "primary" | "plain" | "danger" }) {
  const { variant = "primary", className = "", ...rest } = props;
  const look =
    variant === "primary"
      ? "bg-brand text-brand-ink"
      : variant === "danger"
        ? "border border-risk text-risk"
        : "border border-line bg-surface text-ink";
  return <button {...rest} className={`rounded-md px-3 py-2 text-sm font-medium disabled:opacity-50 ${look} ${className}`} />;
}

export function ErrorNote({ message }: { message: string | null }) {
  if (!message) return null;
  return <p role="alert" className="rounded-md bg-risk/10 px-3 py-2 text-sm text-risk">{message}</p>;
}

export function AuthFrame({ title, sub, children }: { title: string; sub?: string; children: React.ReactNode }) {
  return (
    <main className="mx-auto flex min-h-[80dvh] max-w-sm flex-col justify-center p-6">
      <p className="mb-6 text-sm font-semibold tracking-wide text-brand">IMPERIUM</p>
      <h1 className="mb-1 text-2xl font-semibold">{title}</h1>
      {sub ? <p className="mb-6 text-sm text-muted">{sub}</p> : <div className="mb-6" />}
      {children}
    </main>
  );
}
