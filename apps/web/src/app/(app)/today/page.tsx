import { Card, Empty, PageTitle } from "@/components/ui";

export default function Page() {
  return (
    <>
      <PageTitle sub="Check-in opens 08:00, due 10:30 WAT">Today</PageTitle>
      <Card title="Check-in">
        <Empty>Your questions for today appear here from Sprint 2.</Empty>
      </Card>
    </>
  );
}
