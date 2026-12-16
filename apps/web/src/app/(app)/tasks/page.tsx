import { Card, Empty, PageTitle } from "@/components/ui";

export default function Page() {
  return (
    <>
      <PageTitle sub="Overdue, due today, this week, waiting on others">My Tasks</PageTitle>
      <Card title="Tasks">
        <Empty>Your tasks appear here from Sprint 3.</Empty>
      </Card>
    </>
  );
}
