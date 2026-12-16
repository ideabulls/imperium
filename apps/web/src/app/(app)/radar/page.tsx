import { Card, Empty, PageTitle } from "@/components/ui";

export default function Page() {
  return (
    <>
      <PageTitle sub="Where things stand">Company Radar</PageTitle>
      <Card title="Today">
        <Empty>The founder home fills in from Sprint 5.</Empty>
      </Card>
    </>
  );
}
