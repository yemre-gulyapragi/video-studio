"use client";

import { useState } from "react";
import { Button, Card, ErrorText, LinkButton, PageHeader } from "@/components/ui";
import { api, formatMinutes } from "@/lib/api";
import type { Workflow } from "@/lib/types";
import { useLoad } from "@/lib/useLoad";

export default function WorkflowsPage() {
  const { data: workflows, reload } = useLoad<Workflow[]>("/api/workflows");
  const [error, setError] = useState<string | null>(null);

  const run = async (action: () => Promise<unknown>) => {
    try {
      setError(null);
      await action();
      await reload();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  };

  return (
    <>
      <PageHeader title="Workflow'lar">
        <LinkButton href="/workflows/edit/">Yeni workflow</LinkButton>
      </PageHeader>
      <ErrorText error={error} />
      <Card className="mt-2 divide-y divide-slate-800 p-0">
        {workflows?.length === 0 && <div className="p-5 text-sm text-slate-400">Henüz workflow yok.</div>}
        {workflows?.map((wf) => (
          <div key={wf.id} className="flex items-center justify-between gap-4 px-5 py-4">
            <div>
              <div className="font-medium">{wf.name || "(adsız)"}</div>
              <div className="text-xs text-slate-400">
                {wf.character_names.join(", ") || "karakter yok"} · {wf.video_count} video · laptop tahmini{" "}
                {formatMinutes(wf.est_minutes)}
              </div>
              {wf.missing.length > 0 && (
                <div className="mt-1 text-xs text-rose-400">
                  Eksik: {wf.missing.map((m) => m.label).join(", ")}
                </div>
              )}
            </div>
            <div className="flex shrink-0 gap-2">
              <LinkButton href={`/videos/new/?workflow=${wf.id}`} disabled={wf.missing.length > 0}>
                Yeni video
              </LinkButton>
              <LinkButton href={`/workflows/edit/?id=${wf.id}`} variant="ghost">
                Düzenle
              </LinkButton>
              <Button variant="ghost" onClick={() => run(() => api.post(`/api/workflows/${wf.id}/duplicate`))}>
                Kopyala
              </Button>
              <Button
                variant="danger"
                onClick={() =>
                  confirm(`"${wf.name}" silinsin mi?`) && run(() => api.del(`/api/workflows/${wf.id}`))
                }
              >
                Sil
              </Button>
            </div>
          </div>
        ))}
      </Card>
    </>
  );
}
