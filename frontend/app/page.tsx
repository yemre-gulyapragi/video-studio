import { Suspense } from "react";
import PowerBanner from "@/components/PowerBanner";
import WorkflowList from "@/components/WorkflowList";
import WorkflowForm from "./workflows/edit/WorkflowForm";

/** Açılış ekranı: önce yeni workflow, altında var olan workflow'lar. */
export default function Page() {
  return (
    <>
      <PowerBanner />
      <Suspense fallback={<p className="text-sm text-slate-400">Yükleniyor...</p>}>
        <WorkflowForm home />
      </Suspense>
      <h2 className="mt-10 mb-1 text-lg font-medium">Var olan workflow&apos;lar</h2>
      <WorkflowList />
    </>
  );
}
