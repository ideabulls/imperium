const env = process.env.NEXT_PUBLIC_APP_ENV ?? "local";

export const isProduction = env === "production";
export const envLabel = env.toUpperCase();

export function EnvBanner() {
  if (isProduction) return null;
  return (
    <div className="striped-warn sticky top-0 z-50 h-6 px-3 text-center text-xs font-semibold leading-6 tracking-wide text-white">
      {envLabel} — test data only
    </div>
  );
}
