import { Card, Empty, PageTitle } from "@/components/ui";

export default function Page() {
  return (
    <>
      <PageTitle sub="Released by 11:30 WAT">Daily Instructions</PageTitle>
      <Card title="Today&apos;s sheet">
        <Empty>Bimad&apos;s note, your top 3, new tasks, meetings and guidance appear here from Sprint 4.</Empty>
      </Card>
    </>
  );
}
