"use client";

import Link from "next/link";
import PowerBanner from "@/components/PowerBanner";
import { Card, LinkButton, PageHeader, StatusBadge } from "@/components/ui";
import type { Dashboard, Video, Workflow } from "@/lib/types";
import { useLoad } from "@/lib/useLoad";

const WORKER_LABELS: Record<string, string> = { aktif: "çalışıyor", kapali: "kapalı", beklemede: "beklemede" };

export default function DashboardPage() {
  const { data: summary } = useLoad<Dashboard>("/api/dashboard", 3000);
  const { data: workflows } = useLoad<Workflow[]>("/api/workflows");
  const { data: videos } = useLoad<Video[]>("/api/videos", 3000);

  const stats = [
    { label: "Onay bekleyen", value: summary?.waiting_approval ?? 0 },
    { label: "Hikayesi yazılan", value: summary?.writing ?? 0 },
    { label: "Görselleri çizilen", value: summary?.drawing ?? 0 },
    { label: "Kuyrukta / üretimde", value: summary?.in_queue ?? 0 },
    { label: "Duraklatılan", value: summary?.paused ?? 0 },
    { label: "Tamamlanan", value: summary?.done ?? 0 },
    { label: "Bu ay bulut harcaması", value: `${(summary?.month_cloud_cost_tl ?? 0).toFixed(2)} TL` },
  ];
  const laptop = summary?.workers.find((w) => w.kind === "laptop");
  const runpod = summary?.workers.find((w) => w.kind === "runpod");
  const workerLabel = (status?: string) => WORKER_LABELS[status ?? ""] ?? "boşta";

  return (
    <>
      <PageHeader title="Dashboard">
        <LinkButton href="/workflows/edit/">Yeni workflow</LinkButton>
      </PageHeader>
      <PowerBanner />

      <div className="mb-8 grid grid-cols-4 gap-4 xl:grid-cols-7">
        {stats.map((s) => (
          <Card key={s.label}>
            <div className="text-xs text-slate-400">{s.label}</div>
            <div className="mt-1 text-2xl font-semibold">{s.value}</div>
          </Card>
        ))}
      </div>
      {summary?.cloud_warn && (
        <div className="-mt-4 mb-4 rounded-md border border-amber-800 bg-amber-950/40 px-4 py-3 text-sm text-amber-200">
          Bu ay bulut harcaması {summary.month_cloud_cost_tl.toFixed(2)} TL. Uyarı eşiği {summary.cloud_warn_tl.toFixed(2)} TL.
          Yeni iş yine gönderilebilir; harcama işçiyi durdurmaz.
        </div>
      )}
      <p className="-mt-2 mb-8 text-xs text-slate-500">
        Laptop işçisi: {workerLabel(laptop?.status)}. Bulut işçisi: {workerLabel(runpod?.status)}. Bulut yalnızca bir işte
        &quot;Buluta gönder&quot; dersen çalışır; kapanma, hata veya meşguliyet işi kendiliğinden taşımaz.
      </p>

      <h2 className="mb-3 text-lg font-medium">Workflow&apos;lar</h2>
      <div className="mb-8 grid grid-cols-3 gap-4">
        {workflows?.length === 0 && (
          <Card className="col-span-3 text-sm text-slate-400">
            Henüz workflow yok. Önce Karakter Kütüphanesi&apos;nde bir karakter, sonra bir workflow oluştur.
          </Card>
        )}
        {workflows?.map((wf) => (
          <Card key={wf.id} className="flex flex-col gap-3">
            <div className="flex items-start justify-between gap-2">
              <div className="font-medium">{wf.name || "(adsız)"}</div>
              {wf.missing.length ? (
                <span className="text-xs text-rose-400">{wf.missing.length} eksik</span>
              ) : (
                <span className="text-xs text-emerald-400">hazır</span>
              )}
            </div>
            <div className="text-xs text-slate-400">
              {wf.character_names.join(", ") || "karakter yok"} · {wf.video_count} video
            </div>
            <div className="mt-auto flex gap-2">
              <LinkButton href={`/videos/new/?workflow=${wf.id}`} disabled={wf.missing.length > 0}>
                Yeni video
              </LinkButton>
              <LinkButton href={`/workflows/edit/?id=${wf.id}`} variant="ghost">
                Düzenle
              </LinkButton>
            </div>
          </Card>
        ))}
      </div>

      <h2 className="mb-3 text-lg font-medium">Son videolar</h2>
      <Card className="divide-y divide-slate-800 p-0">
        {videos?.length === 0 && <div className="p-5 text-sm text-slate-400">Henüz video yok.</div>}
        {videos?.slice(0, 8).map((v) => (
          <Link
            key={v.id}
            href={`/videos/view/?id=${v.id}`}
            className="flex items-center justify-between px-5 py-3 hover:bg-slate-800/50"
          >
            <div>
              <div className="text-sm">{v.topic || "(konu yok)"}</div>
              <div className="text-xs text-slate-500">{v.workflow_name}</div>
            </div>
            <StatusBadge status={v.status} label={v.status_label} />
          </Link>
        ))}
      </Card>
    </>
  );
}
