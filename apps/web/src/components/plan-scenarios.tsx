import { Statements } from "@/components/plan-item";
import { Card, Empty } from "@/components/ui";
import { cash, SCENARIO, type Plan, type Scenario } from "@/lib/plans";

const num = (n: number) => n.toLocaleString("en-GB");

function rows(cur: string): [string, (s: Scenario) => string][] {
  const m = (n: number | null) => (n === null ? "Not known" : cash(n, cur));
  return [
    ["Q1", (s) => m(s.quarters.Q1)],
    ["Q2", (s) => m(s.quarters.Q2)],
    ["Q3", (s) => m(s.quarters.Q3)],
    ["Q4", (s) => m(s.quarters.Q4)],
    ["Compared with last year", (s) => (s.times_last_year === null ? "Not known" : `${num(s.times_last_year)} times`)],
    ["Project costs, at last year's rate", (s) => m(s.project_costs)],
    ["Operating costs", (s) => m(s.operating_costs)],
    ["Profit", (s) => m(s.profit)],
    ["Average contract (assumed)", (s) => m(s.average_deal)],
    ["Contracts to sign", (s) => num(s.deals)],
    ["Proposals to send", (s) => `${num(s.proposals)} at ${num(s.win_rate_pct)}% won`],
    ["Client meetings", (s) => num(s.meetings)],
  ];
}

export function PlanScenarios({ plan }: { plan: Plan }) {
  if (!plan.scenarios.length) return <Card title="Scenarios" icon="layers"><Empty>Not written yet.</Empty></Card>;
  return (
    <div className="flex flex-col gap-4">
      <Card title={`Three scenarios for ${plan.year}`} icon="layers" tone="ai">
        <p className="mb-3 text-sm text-muted">Suggestions from Imperium, not targets you approved. A quarter target you approved is kept in the base case.</p>
        <div className="overflow-x-auto">
          <table className="w-full min-w-[640px] text-sm">
            <thead>
              <tr className="border-b border-line text-left align-top">
                <th scope="col" className="w-1/4 py-2 pr-3 font-medium text-muted">Revenue</th>
                {plan.scenarios.map((s) => (
                  <th key={s.key} scope="col" className={`px-3 py-2 ${s.key === "base" ? "bg-brand/[0.06]" : ""}`}>
                    <span className="font-semibold text-ink">{SCENARIO[s.key][0]}</span>
                    <span className="block font-display text-xl font-semibold tabular-nums text-ink">{cash(s.revenue, plan.currency)}</span>
                    <span className="block text-xs font-normal text-muted">{SCENARIO[s.key][1]}</span>
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-line/60">
              {rows(plan.currency).map(([name, value]) => (
                <tr key={name}>
                  <th scope="row" className="py-2 pr-3 text-left font-normal text-muted">{name}</th>
                  {plan.scenarios.map((s) => <td key={s.key} className={`px-3 py-2 tabular-nums text-ink ${s.key === "base" ? "bg-brand/[0.06]" : ""} ${name === "Profit" ? "font-semibold" : ""}`}>{value(s)}</td>)}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>
      <div className="grid gap-4 lg:grid-cols-3">
        {plan.scenarios.map((s) => (
          <Card key={s.key} title={SCENARIO[s.key][0]}>
            <p className="mb-1.5 text-xs font-semibold text-muted">Assumptions</p>
            <Statements rows={s.assumptions} sources={plan.sources} />
            <p className="mb-1.5 mt-4 text-xs font-semibold text-muted">Sales work needed</p>
            <ul className="flex list-disc flex-col gap-1.5 pl-4 text-sm text-ink">{s.sales_activity.map((a, n) => <li key={n}>{a}</li>)}</ul>
          </Card>
        ))}
      </div>
    </div>
  );
}
