"use client";

import { Button, Progress } from "@/components/ui";
import { api } from "@/lib/api";
import type { Options, Video } from "@/lib/types";

const PRODUCING = new Set(["kuyrukta", "uretiliyor"]);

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
  const counts: Record<string, [number, number]> = {
    ses: [lines.filter((s) => s.audio_path).length, lines.length],
    altyazi: [lines.filter((s) => s.words_json).length, lines.length],
    klip: [scenes.filter((s) => s.status === "tamamlandi").length, scenes.length],
    birlestirme: [video.status === "tamamlandi" ? 1 : 0, 1],
  };
  const stages = options.production_stages.map((o) => o.value);
  const current = stages.indexOf(video.stage);
  const done = video.status === "tamamlandi";

  return (
    <>
      <div className="mb-3 flex items-center gap-3">
        <Progress value={video.progress} />
        <span className="w-12 text-right text-sm">{Math.round(video.progress * 100)}%</span>
      </div>
      <ol className="mb-3 grid grid-cols-4 gap-2">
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
            title={s.line ? `${s.speaker_name}: ${s.line}` : "konuşma yok"}
            className={`rounded px-2 py-0.5 text-xs ${
              s.status === "tamamlandi"
                ? "bg-emerald-500/20 text-emerald-300"
                : s.audio_path
                  ? "bg-indigo-500/20 text-indigo-300"
                  : "bg-slate-800 text-slate-400"
            }`}
          >
            {s.order}
            {s.audio_duration ? ` · ${s.audio_duration.toFixed(1)} sn` : ""}
          </span>
        ))}
      </div>
      <div className="flex gap-2">
        {PRODUCING.has(video.status) && (
          <Button variant="ghost" onClick={() => act(() => api.post(`/api/videos/${video.id}/pause`))}>
            Duraklat
          </Button>
        )}
        {video.status === "duraklatildi" && (
          <Button onClick={() => act(() => api.post(`/api/videos/${video.id}/resume`))}>Devam et</Button>
        )}
        {video.status === "hata" && (
          <Button onClick={() => act(() => api.post(`/api/videos/${video.id}/resume`))}>Kaldığı yerden tekrar dene</Button>
        )}
        {[...PRODUCING, "duraklatildi", "hata"].includes(video.status) && (
          <Button variant="danger" onClick={() => act(() => api.post(`/api/videos/${video.id}/cancel`))}>
            İptal
          </Button>
        )}
      </div>
      {video.error && <p className="mt-2 text-sm text-rose-400">{video.error}</p>}
      <p className="mt-2 text-xs text-slate-500">
        Biten replik ve klipler diske yazılır; duraklatılan veya kapanan iş kaldığı yerden devam eder. Bu fazda &quot;video&quot; sahneleri de
        kamera hareketiyle yapılır; gerçek video klip ve dudak senkronu Faz 5&apos;te.
      </p>
    </>
  );
}
