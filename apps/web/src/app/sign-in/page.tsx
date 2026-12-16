export default function SignIn() {
  return (
    <main className="mx-auto flex min-h-[80dvh] max-w-sm flex-col justify-center p-6">
      <h1 className="mb-1 text-3xl font-semibold">Imperium</h1>
      <p className="mb-8 text-sm text-muted">Afroshine&apos;s management rhythm, every working day.</p>
      {/* Sprint 1 wires this form to POST /api/v1/auth/sign-in (lockout and two-factor in the API). */}
      <form className="flex flex-col gap-3">
        <label className="text-sm font-medium" htmlFor="email">Work email</label>
        <input id="email" name="email" type="email" autoComplete="username" required
          className="rounded-md border border-line bg-surface px-3 py-2" />
        <label className="text-sm font-medium" htmlFor="password">Password</label>
        <input id="password" name="password" type="password" autoComplete="current-password" required
          className="rounded-md border border-line bg-surface px-3 py-2" />
        <button type="submit" className="mt-2 rounded-md bg-brand px-3 py-2 font-medium text-brand-ink">
          Sign in
        </button>
      </form>
      <p className="mt-6 text-xs text-muted">Forgot your password? Ask Bimad to reset it.</p>
    </main>
  );
}
