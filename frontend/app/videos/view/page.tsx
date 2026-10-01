import { Suspense } from "react";
import VideoView from "./VideoView";

export default function Page() {
  return (
    <Suspense fallback={<p className="text-sm text-slate-400">Yükleniyor...</p>}>
      <VideoView />
    </Suspense>
  );
}
