"use client";

import { useRouter } from "next/navigation";
import { TaskForm } from "@/components/task-form";
import { Card, PageTitle } from "@/components/ui";

export default function NewTask() {
  const router = useRouter();
  return (
    <>
      <PageTitle sub="The owner is notified in the app and has 2 working hours to acknowledge.">New task</PageTitle>
      <Card title="Task">
        <TaskForm submitLabel="Create task" onSaved={(t) => router.replace(`/tasks/${t.id}`)} />
      </Card>
    </>
  );
}
