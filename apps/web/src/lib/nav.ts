export type Role = "founder" | "employee";

export type NavItem = { href: string; label: string; roles: Role[] };

// Employee workspace and founder screens from the consolidated design (sections B and C).
export const NAV: NavItem[] = [
  { href: "/radar", label: "Radar", roles: ["founder"] },
  { href: "/queue", label: "Queue", roles: ["founder"] },
  { href: "/today", label: "Today", roles: ["employee"] },
  { href: "/instructions", label: "Instructions", roles: ["employee"] },
  { href: "/tasks", label: "Tasks", roles: ["founder", "employee"] },
  { href: "/week", label: "My Week", roles: ["employee"] },
];

export function navFor(role: Role): NavItem[] {
  return NAV.filter((i) => i.roles.includes(role));
}
