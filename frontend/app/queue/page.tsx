"use client";

import Link from "next/link";
import { useState } from "react";
import PowerBanner from "@/components/PowerBanner";
import { Button, Card, ErrorText, PageHeader, Progress, StatusBadge } from "@/components/ui";
import { api, formatMinutes } from "@/lib/api";
import type { Video } from "@/lib/types";
import { useLoad } from "@/lib/useLoad";

const GROUPS = [
  { title: "Bulutta", statuses: ["buluta_gonderildi"] },
  { title: "Üretimde ve kuyrukta", statuses: ["uretiliyor", "kuyrukta"] },
  { title: "Duraklatılan ve yarım kalan", statuses: ["duraklatildi", "yarim_kaldi"] },
  { title: "Hikayesi yazılan", statuses: ["hikaye_yaziliyor", "hikaye_hatasi"] },
  { title: "Görselleri çizilen", statuses: ["gorsel_uretiliyor", "gorsel_hatasi"] },
  { title: "Onay bekleyen", statuses: ["hikaye_onayi", "storyboard_onayi", "muzik_bekliyor", "hazir"] },
  { title: "Biten", statuses: ["tamamlandi", "iptal", "hata"] },
];

export default function QueuePage() {
  const { data: videos, reload } = useLoad<Video[]>("/api/videos", 1500);
  const [error, setError] = useState<string | null>(null);

  const act = async (path: string) => {
    try {
      setError(null);
      await api.post(path);
      await reload();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  };

  return (
    <>
      <PageHeader title="Üretim Kuyruğu" />
      <PowerBanner onChange={() => void reload()} />
      <ErrorText error={error} />
      <div className="mt-2 flex flex-col gap-6">
        {GROUPS.map((g) => {
          const rows = (videos ?? []).filter((v) => g.statuses.includes(v.status));
          return (
            <section key={g.title}>
              <h2 className="mb-2 text-sm font-medium text-slate-400">
                {g.title} ({rows.length})
              </h2>
              <Card className="divide-y divide-slate-800 p-0">
                {rows.length === 0 && <div className="px-5 py-3 text-sm text-slate-500">Yok</div>}
                {rows.map((v) => (
                  <div key={v.id} className="flex items-center gap-4 px-5 py-3">
                    <Link href={`/videos/view/?id=${v.id}`} className="min-w-0 flex-1">
                      <div className="truncate text-sm hover:underline">{v.topic || "(konu yok)"}</div>
                      <div className="text-xs text-slate-500">
                        {v.workflow_name} · {v.worker === "runpod" ? "RunPod" : "laptop"} · tahmini {formatMinutes(v.est_minutes)}
                        {v.worker === "runpod" ? ` · ${v.est_cost_tl.toFixed(2)} TL` : ""}
                      </div>
                    </Link>
                    {["uretiliyor", "kuyrukta", "buluta_gonderildi", "duraklatildi", "yarim_kaldi"].includes(v.status) && (
                      <div className="w-40">
                        <Progress value={v.progress} />
                      </div>
                    )}
                    <StatusBadge status={v.status} label={v.status_label} />
                    <div className="flex gap-2">
                      {["uretiliyor", "kuyrukta", "buluta_gonderildi"].includes(v.status) && (
                        <Button variant="ghost" onClick={() => act(`/api/videos/${v.id}/pause`)}>
                          Duraklat
                        </Button>
                      )}
                      {["duraklatildi", "yarim_kaldi"].includes(v.status) && (
                        <Button onClick={() => act(`/api/videos/${v.id}/resume`)}>Devam et</Button>
                      )}
                      {["uretiliyor", "kuyrukta", "buluta_gonderildi", "duraklatildi", "yarim_kaldi"].includes(v.status) && (
                        <Button variant="danger" onClick={() => act(`/api/videos/${v.id}/cancel`)}>
                          İptal
                        </Button>
                      )}
                    </div>
                  </div>
                ))}
              </Card>
            </section>
          );
        })}
      </div>
    </>
  );
}
