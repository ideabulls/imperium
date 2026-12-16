import { Card, Empty, PageTitle } from "@/components/ui";

export default function Page() {
  return (
    <>
      <PageTitle sub="Commitments, availability and your scorecard">My Week</PageTitle>
      <Card title="This week">
        <Empty>Monday commitments and Friday close-out arrive in Sprint 4.</Empty>
      </Card>
    </>
  );
}
