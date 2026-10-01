import { Suspense } from "react";
import NewVideoForm from "./NewVideoForm";

export default function Page() {
  return (
    <Suspense fallback={<p className="text-sm text-slate-400">Yükleniyor...</p>}>
      <NewVideoForm />
    </Suspense>
  );
}
