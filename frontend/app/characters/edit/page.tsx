import { Suspense } from "react";
import CharacterForm from "./CharacterForm";

export default function Page() {
  return (
    <Suspense fallback={<p className="text-sm text-slate-400">Yükleniyor...</p>}>
      <CharacterForm />
    </Suspense>
  );
}
