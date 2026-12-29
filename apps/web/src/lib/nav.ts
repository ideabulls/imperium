import type { IconName } from "@/components/icons";

export type Role = "founder" | "manager" | "employee";

export type NavGroup = "my-day" | "executive" | "operations" | "intelligence" | "administration";

export type NavItem = {
  href: string;
  label: string;
  roles: Role[];
  archiversOnly?: boolean;
  group: NavGroup;
  icon: IconName;
  // Shown in the account menu instead of the sidebar groups.
  accountMenu?: boolean;
};

export const GROUPS: { key: NavGroup; label: string }[] = [
  { key: "my-day", label: "My day" },
  { key: "executive", label: "Executive" },
  { key: "operations", label: "Operations" },
  { key: "intelligence", label: "Intelligence" },
  { key: "administration", label: "Administration" },
];

// Who sees each screen is unchanged; only grouping, labels and icons are presentation.
export const NAV: NavItem[] = [
  { href: "/today", label: "Today", roles: ["employee", "manager"], group: "my-day", icon: "sunrise" },
  { href: "/my-plan", label: "My Plan", roles: ["employee", "manager"], group: "my-day", icon: "target" },

  { href: "/radar", label: "Radar", roles: ["founder"], group: "executive", icon: "radar" },
  { href: "/brief", label: "Chairman Brief", roles: ["founder"], group: "executive", icon: "crown" },
  { href: "/strategy", label: "Strategy", roles: ["founder", "employee", "manager"], group: "executive", icon: "target" },
  { href: "/planning", label: "Strategic Planning", roles: ["founder"], group: "executive", icon: "calendar" },
  { href: "/objectives", label: "Objectives", roles: ["founder", "employee", "manager"], group: "executive", icon: "flag" },
  { href: "/queue", label: "Verification Queue", roles: ["founder"], group: "executive", icon: "shield" },

  { href: "/logs", label: "Daily Logs", roles: ["founder", "employee", "manager"], group: "operations", icon: "notebook" },
  { href: "/instructions", label: "Instructions", roles: ["founder", "employee", "manager"], group: "operations", icon: "clipboard" },
  { href: "/tasks", label: "Tasks", roles: ["founder", "employee", "manager"], group: "operations", icon: "tasks" },
  { href: "/escalations", label: "Escalations", roles: ["founder"], group: "operations", icon: "alert" },
  { href: "/meetings", label: "Meetings", roles: ["founder", "employee", "manager"], group: "operations", icon: "meetings" },
  { href: "/week", label: "Team week", roles: ["founder", "employee", "manager"], group: "operations", icon: "week" },

  { href: "/brain", label: "Corporate Brain", roles: ["founder", "employee", "manager"], group: "intelligence", icon: "brain" },
  { href: "/context", label: "Company Context", roles: ["founder", "employee", "manager"], group: "intelligence", icon: "context" },
  { href: "/sales", label: "Sales", roles: ["founder", "employee", "manager"], group: "intelligence", icon: "growth" },
  { href: "/report", label: "Weekly Reports", roles: ["founder"], group: "intelligence", icon: "report" },

  { href: "/people", label: "People", roles: ["founder"], group: "administration", icon: "people" },
  { href: "/responsibilities", label: "Areas", roles: ["founder"], group: "administration", icon: "layers" },
  { href: "/calendar", label: "Calendar", roles: ["founder", "employee", "manager"], group: "administration", icon: "calendar" },
  { href: "/archive", label: "Files", roles: ["founder", "employee", "manager"], archiversOnly: true, group: "administration", icon: "archive" },
  { href: "/import", label: "Import", roles: ["founder", "employee", "manager"], group: "administration", icon: "upload" },
  { href: "/golive", label: "Go-live", roles: ["founder"], group: "administration", icon: "rocket" },
  { href: "/settings", label: "Settings", roles: ["founder"], group: "administration", icon: "settings" },
  { href: "/audit", label: "Audit", roles: ["founder"], group: "administration", icon: "audit" },

  { href: "/profile", label: "My profile", roles: ["employee", "manager"], group: "my-day", icon: "user", accountMenu: true },
  { href: "/phone", label: "Phone app", roles: ["founder", "employee", "manager"], group: "my-day", icon: "phone", accountMenu: true },
];

export function navFor(role: Role, flags: { is_coordinator?: boolean; is_knowledge_curator?: boolean } = {}): NavItem[] {
  const archiver = role === "founder" || !!flags.is_coordinator || !!flags.is_knowledge_curator;
  return NAV.filter((i) => i.roles.includes(role) && (!i.archiversOnly || archiver));
}

// Sidebar sections for a person: only groups they have links in.
export function groupsFor(items: NavItem[]) {
  return GROUPS.map((g) => ({ ...g, items: items.filter((i) => i.group === g.key && !i.accountMenu) })).filter((g) => g.items.length);
}

// The phone tab bar: four main screens, then "More".
export const PHONE_TABS: Record<"founder" | "staff", string[]> = {
  founder: ["/radar", "/queue", "/brief", "/tasks"],
  staff: ["/today", "/instructions", "/tasks", "/context"],
};

export const PHONE_LABEL: Record<string, string> = {
  "/queue": "Queue",
  "/brief": "Brief",
  "/context": "Share",
};
