"use client";

import PowerBanner from "@/components/PowerBanner";
import { Button, Progress } from "@/components/ui";
import { api } from "@/lib/api";
import type { Options, Video } from "@/lib/types";

const PRODUCING = new Set(["kuyrukta", "uretiliyor", "buluta_gonderildi"]);

export default function ProductionStep({
  video,
  options,
  act,
}: {
  video: Video;
  options: Options;
  act: (action: () => Promise<Video>) => Promise<void>;
}) {
  const scenes = video.scenes ?? [];
  const lines = scenes.filter((s) => s.line.trim());
  const talking = lines.filter((s) => s.speaker_character_id);
  const counts: Record<string, [number, number]> = {
    ses: [lines.filter((s) => s.audio_path).length, lines.length],
    altyazi: [lines.filter((s) => s.words_json).length, lines.length],
    klip: [scenes.filter((s) => s.status === "tamamlandi").length, scenes.length],
    dudak: [talking.filter((s) => s.lip_status === "tamam" || s.lip_status === "atlandi").length, talking.length],
    birlestirme: [video.status === "tamamlandi" ? 1 : 0, 1],
  };
  const skipped = scenes.filter((s) => s.lip_status === "atlandi");
  if (video.worker === "runpod") {
    const stageLabel = options.production_stages.find((o) => o.value === video.stage)?.label;
    const where =
      video.status !== "buluta_gonderildi"
        ? video.status_label
        : video.stage === "kuyruk"
          ? "RunPod kuyruğunda (makine açılıyor)"
          : stageLabel
            ? `RunPod: ${stageLabel.toLowerCase()}`
            : "RunPod çalışıyor";
    return (
      <>
        <div className="mb-3 flex items-center gap-3">
          <Progress value={video.progress} />
          <span className="w-12 text-right text-sm">{Math.round(video.progress * 100)}%</span>
        </div>
        <p className="mb-2 text-sm text-slate-300">
          {where}
          {video.cloud_job_id ? ` · ${video.cloud_job_id}` : ""}
          {video.actual_cost_tl ? ` · ${video.actual_cost_tl.toFixed(2)} TL` : ` · tahmini ${video.est_cost_tl.toFixed(2)} TL`}
        </p>
        <div className="flex gap-2">
          {video.status === "buluta_gonderildi" && (
            <Button variant="ghost" onClick={() => act(() => api.post(`/api/videos/${video.id}/pause`))}>
              Duraklat
            </Button>
          )}
          {["duraklatildi", "hata"].includes(video.status) && (
            <Button onClick={() => act(() => api.post(`/api/videos/${video.id}/resume`))}>Aynı işçide tekrar gönder</Button>
          )}
          {["buluta_gonderildi", "duraklatildi", "hata"].includes(video.status) && (
            <Button variant="danger" onClick={() => act(() => api.post(`/api/videos/${video.id}/cancel`))}>
              İptal
            </Button>
          )}
        </div>
        {video.error && <p className="mt-2 text-sm text-rose-400">{video.error}</p>}
        <p className="mt-2 text-xs text-slate-500">
          Bu video baştan sona RunPod&apos;da üretilir. Hata veya süre dolması işi laptoba taşımaz. Sonuç parça parça, uygulama
          açıkken çıktı klasörüne iner; RunPod bitmiş sonucu 30 dakika saklar. Duraklatıp devam etmek işi aynı uç noktaya baştan
          gönderir.
        </p>
      </>
    );
  }
  const stages = options.production_stages.map((o) => o.value);
  const current = stages.indexOf(video.stage);
  const done = video.status === "tamamlandi";

  return (
    <>
      {PRODUCING.has(video.status) && <PowerBanner />}
      <div className="mb-3 flex items-center gap-3">
        <Progress value={video.progress} />
        <span className="w-12 text-right text-sm">{Math.round(video.progress * 100)}%</span>
      </div>
      <ol className="mb-3 grid grid-cols-5 gap-2">
        {options.production_stages.map((o, i) => {
          const [n, total] = counts[o.value];
          const state = done || i < current ? "done" : i === current ? "active" : "later";
          return (
            <li
              key={o.value}
              className={`rounded-md border px-3 py-2 text-xs ${
                state === "done"
                  ? "border-emerald-800 text-emerald-300"
                  : state === "active"
                    ? "border-indigo-500 text-indigo-200"
                    : "border-slate-800 text-slate-500"
              }`}
            >
              <div className="font-medium">
                {state === "done" ? "✓ " : state === "active" && video.status === "uretiliyor" ? "● " : ""}
                {o.label}
              </div>
              {o.value !== "birlestirme" && (
                <div className="mt-0.5 opacity-80">
                  {n} / {total}
                </div>
              )}
            </li>
          );
        })}
      </ol>
      <div className="mb-3 flex flex-wrap gap-1.5">
        {scenes.map((s) => (
          <span
            key={s.id}
            title={[s.line ? `${s.speaker_name}: ${s.line}` : "konuşma yok", s.lip_note].filter(Boolean).join("\n")}
            className={`rounded px-2 py-0.5 text-xs ${
              s.lip_status === "atlandi"
                ? "bg-amber-500/20 text-amber-300"
                : s.status === "tamamlandi" && s.lip_status !== "bekliyor"
                  ? "bg-emerald-500/20 text-emerald-300"
                  : s.audio_path
                    ? "bg-indigo-500/20 text-indigo-300"
                    : "bg-slate-800 text-slate-400"
            }`}
          >
            {s.order} · {s.kind === "video" ? "video" : "kamera"}
            {s.audio_duration ? ` · ${s.audio_duration.toFixed(1)} sn` : ""}
            {s.lip_status === "tamam" ? " · dudak" : ""}
          </span>
        ))}
      </div>
      {skipped.length > 0 && (
        <p className="mb-3 text-xs text-amber-300">
          {skipped.map((s) => `Sahne ${s.order}: ${s.lip_note || "ağız hareketi atlandı"}`).join(" · ")}. Bu sahnelerde klip
          olduğu gibi kullanıldı.
        </p>
      )}
      <div className="flex gap-2">
        {PRODUCING.has(video.status) && (
          <Button variant="ghost" onClick={() => act(() => api.post(`/api/videos/${video.id}/pause`))}>
            Duraklat
          </Button>
        )}
        {["duraklatildi", "yarim_kaldi"].includes(video.status) && (
          <Button onClick={() => act(() => api.post(`/api/videos/${video.id}/resume`))}>Devam et</Button>
        )}
        {video.status === "hata" && (
          <Button onClick={() => act(() => api.post(`/api/videos/${video.id}/resume`))}>Kaldığı yerden tekrar dene</Button>
        )}
        {[...PRODUCING, "duraklatildi", "yarim_kaldi", "hata"].includes(video.status) && (
          <Button variant="danger" onClick={() => act(() => api.post(`/api/videos/${video.id}/cancel`))}>
            İptal
          </Button>
        )}
      </div>
      {video.error && <p className="mt-2 text-sm text-rose-400">{video.error}</p>}
      {video.status === "yarim_kaldi" && (
        <p className="mt-2 text-sm text-amber-300">
          Uygulama bu iş üretilirken kapanmış. Biten parçalar duruyor; &quot;Devam et&quot; kalan parçadan sürdürür.
        </p>
      )}
      <p className="mt-2 text-xs text-slate-500">
        Biten replik, klip parçası ve dudak klibi diske yazılır; duraklatılan veya kapanan iş kaldığı yerden devam eder. &quot;Video&quot;
        sahneleri API / Motor Ayarları&apos;nda seçili video modeliyle üretilir (Wan 2.2 hızlı animasyonda 5 sn&apos;lik çekim ~5 dakika),
        &quot;kamera&quot; sahneleri görsel üzerine kamera hareketidir.
      </p>
    </>
  );
}
