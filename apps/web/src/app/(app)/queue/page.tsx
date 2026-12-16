import { Card, Empty, PageTitle } from "@/components/ui";

export default function Page() {
  return (
    <>
      <PageTitle sub="Every proposed output, grouped by person">Verification Queue</PageTitle>
      <Card title="Waiting for you">
        <Empty>Approvals arrive in Sprint 4.</Empty>
      </Card>
    </>
  );
}
