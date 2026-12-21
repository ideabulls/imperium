export type Role = "founder" | "manager" | "employee";

export type NavItem = { href: string; label: string; roles: Role[]; archiversOnly?: boolean };

// Employee workspace and founder screens from the consolidated design (sections B and C).
export const NAV: NavItem[] = [
  { href: "/radar", label: "Radar", roles: ["founder"] },
  { href: "/brief", label: "Brief", roles: ["founder"] },
  { href: "/queue", label: "Queue", roles: ["founder"] },
  { href: "/escalations", label: "Escalations", roles: ["founder"] },
  { href: "/today", label: "Today", roles: ["employee", "manager"] },
  { href: "/logs", label: "Daily Logs", roles: ["founder", "employee", "manager"] },
  { href: "/context", label: "Context", roles: ["founder", "employee", "manager"] },
  { href: "/instructions", label: "Instructions", roles: ["founder", "employee", "manager"] },
  { href: "/tasks", label: "Tasks", roles: ["founder", "employee", "manager"] },
  { href: "/strategy", label: "Strategy", roles: ["founder", "employee", "manager"] },
  { href: "/objectives", label: "Objectives", roles: ["founder", "employee", "manager"] },
  { href: "/meetings", label: "Meetings", roles: ["founder", "employee", "manager"] },
  { href: "/brain", label: "Brain", roles: ["founder", "employee", "manager"] },
  { href: "/sales", label: "Sales", roles: ["founder", "employee", "manager"] },
  { href: "/report", label: "Weekly report", roles: ["founder"] },
  { href: "/week", label: "Week", roles: ["founder", "employee", "manager"] },
  { href: "/calendar", label: "Calendar", roles: ["founder", "employee", "manager"] },
  { href: "/profile", label: "My profile", roles: ["employee", "manager"] },
  { href: "/responsibilities", label: "Areas", roles: ["founder"] },
  { href: "/people", label: "People", roles: ["founder"] },
  { href: "/archive", label: "File archive", roles: ["founder", "employee", "manager"], archiversOnly: true },
  { href: "/import", label: "Import", roles: ["founder", "employee", "manager"] },
  { href: "/golive", label: "Go-live", roles: ["founder"] },
  { href: "/settings", label: "Settings", roles: ["founder"] },
  { href: "/audit", label: "Audit", roles: ["founder"] },
];

export function navFor(role: Role, flags: { is_coordinator?: boolean; is_knowledge_curator?: boolean } = {}): NavItem[] {
  const archiver = role === "founder" || !!flags.is_coordinator || !!flags.is_knowledge_curator;
  return NAV.filter((i) => i.roles.includes(role) && (!i.archiversOnly || archiver));
}
