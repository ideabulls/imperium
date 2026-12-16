import { AppShell } from "@/components/app-shell";

// Sprint 1 replaces this with the signed-in user's role from the API.
export default function SignedInLayout({ children }: { children: React.ReactNode }) {
  return <AppShell role="employee">{children}</AppShell>;
}
