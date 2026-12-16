const env = process.env.NEXT_PUBLIC_APP_ENV ?? "local";

export function EnvBanner() {
  if (env === "production") return null;
  return (
    <div className="bg-warn px-3 py-1 text-center text-xs font-medium text-white">
      {env.toUpperCase()} — test data only
    </div>
  );
}
