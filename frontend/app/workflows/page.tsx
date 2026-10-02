import { LinkButton, PageHeader } from "@/components/ui";
import WorkflowList from "@/components/WorkflowList";

export default function WorkflowsPage() {
  return (
    <>
      <PageHeader title="Workflow'lar">
        <LinkButton href="/">Yeni workflow</LinkButton>
      </PageHeader>
      <WorkflowList />
    </>
  );
}
