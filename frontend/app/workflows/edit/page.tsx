import { Suspense } from "react";
import WorkflowForm from "./WorkflowForm";

export default function Page() {
  return (
    <Suspense fallback={<p className="text-sm text-slate-400">Yükleniyor...</p>}>
      <WorkflowForm />
    </Suspense>
  );
}
