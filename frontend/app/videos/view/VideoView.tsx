"use client";

import { useSearchParams } from "next/navigation";
import { useEffect, useState, type ReactNode } from "react";
import { Button, Card, ErrorText, MissingList, PageHeader, Progress, StatusBadge } from "@/components/ui";
import { api, fileUrl, formatMinutes, getOptions } from "@/lib/api";
import { desktop, useHasDesktop } from "@/lib/desktop";
import type { Options, Video, Workflow } from "@/lib/types";
import { useLoad } from "@/lib/useLoad";

const ORDER = ["hikaye_onayi", "storyboard_onayi", "muzik_bekliyor", "hazir", "kuyrukta", "uretiliyor", "tamamlandi"];
const LIVE = new Set(["kuyrukta", "uretiliyor"]);

function Step({ n, title, state, children }: { n: number; title: string; state: "done" | "active" | "later"; children?: ReactNode }) {
  const ring = { done: "bg-emerald-600", active: "bg-indigo-500", later: "bg-slate-700" }[state];
  return (
    <Card className={state === "later" ? "opacity-50" : ""}>
      <div className="mb-3 flex items-center gap-3">
        <span className={`flex h-6 w-6 items-center justify-center rounded-full text-xs ${ring}`}>{state === "done" ? "✓" : n}</span>
        <h2 className="font-medium">{title}</h2>
      </div>
      {state !== "later" && children}
    </Card>
  );
}

const label = (opts: { value: string | number; label: string }[], v: string | number | null) =>
  opts.find((o) => o.value === v)?.label ?? "-";

export default function VideoView() {
  const id = useSearchParams().get("id");
  const [polling, setPolling] = useState(false);
  const { data: video, setData: setVideo, reload } = useLoad<Video>(id ? `/api/videos/${id}` : null, polling ? 1500 : undefined);
  const { data: wf } = useLoad<Workflow>(video ? `/api/workflows/${video.workflow_id}` : null);
  const [options, setOptions] = useState<Options | null>(null);
  const [draft, setDraft] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const hasDesktop = useHasDesktop();

  useEffect(() => {
    void getOptions().then(setOptions);
  }, []);

  const live = Boolean(video && LIVE.has(video.status));
  if (live !== polling) setPolling(live);

  if (!id) return <p className="text-sm text-slate-400">Video seçilmedi.</p>;
  if (!video || !options) return <p className="text-sm text-slate-400">Yükleniyor...</p>;

  const script = draft ?? video.script;
  const setScript = setDraft;

  const act = async (action: () => Promise<Video>) => {
    try {
      setError(null);
      setVideo(await action());
      setDraft(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
      await reload();
    }
  };

  const idx = ORDER.indexOf(video.status);
  const stateOf = (status: string): "done" | "active" | "later" => {
    const s = ORDER.indexOf(status);
    if (idx < 0) return s <= ORDER.indexOf("uretiliyor") ? "done" : "later";
    return s < idx ? "done" : s === idx ? "active" : "later";
  };
  const productionState: "done" | "active" | "later" =
    video.status === "tamamlandi" ? "done" : ["kuyrukta", "uretiliyor", "duraklatildi", "iptal", "hata"].includes(video.status) ? "active" : "later";
  const scenes = video.scenes ?? [];
  const sceneAspect = (options.platforms.find((p) => p.value === wf?.platform)?.aspect ?? "9:16").replace(":", " / ");
  const startMissing = video.missing.filter((m) => !["story_approved", "storyboard_approved"].includes(m.field));

  return (
    <>
      <PageHeader title={video.topic || "(konu yok)"}>
        <StatusBadge status={video.status} label={video.status_label} />
      </PageHeader>
      <p className="-mt-4 mb-6 text-sm text-slate-400">{video.workflow_name}</p>
      <ErrorText error={error} />

      <div className="mt-2 flex max-w-4xl flex-col gap-4">
        <Step n={1} title="Hikaye onayı (Onay 1)" state={stateOf("hikaye_onayi")}>
          {video.status === "hikaye_onayi" ? (
            <div className="flex flex-col gap-3">
              <textarea rows={10} className="input font-mono" value={script} onChange={(e) => setScript(e.target.value)} />
              <div className="flex gap-2">
                <Button variant="ghost" onClick={() => act(() => api.put(`/api/videos/${video.id}/script`, { script }))}>
                  Düzenlemeyi kaydet
                </Button>
                <Button variant="ghost" disabled title="Faz 2'de Gemini ile">
                  Yeniden yazdır (Faz 2)
                </Button>
                <Button
                  onClick={() =>
                    act(async () => {
                      await api.put(`/api/videos/${video.id}/script`, { script });
                      return api.post<Video>(`/api/videos/${video.id}/approve-story`);
                    })
                  }
                >
                  Hikayeyi onayla
                </Button>
              </div>
            </div>
          ) : (
            <pre className="max-h-48 overflow-auto whitespace-pre-wrap text-sm text-slate-400">{video.script}</pre>
          )}
        </Step>

        <Step n={2} title="Storyboard onayı (Onay 2)" state={stateOf("storyboard_onayi")}>
          <div className="mb-3 grid grid-cols-4 gap-3">
            {scenes.map((s) => (
              <div key={s.id} className="flex flex-col gap-2 rounded-md border border-slate-800 p-2">
                <div
                  className="flex items-center justify-center rounded bg-slate-800 text-xs text-slate-500"
                  style={{ aspectRatio: sceneAspect }}
                >
                  görsel Faz 3
                </div>
                <div className="flex items-center justify-between gap-2 text-xs whitespace-nowrap">
                  <span>Sahne {s.order}</span>
                  <span className={s.kind === "video" ? "text-indigo-300" : "text-slate-400"}>
                    {s.kind === "video" ? "video" : "kamera hareketi"}
                  </span>
                </div>
              </div>
            ))}
          </div>
          {video.status === "storyboard_onayi" && (
            <Button onClick={() => act(() => api.post(`/api/videos/${video.id}/approve-storyboard`))}>Storyboard&apos;u onayla</Button>
          )}
        </Step>

        <Step n={3} title="Müzik" state={stateOf("muzik_bekliyor")}>
          <p className="mb-3 text-sm text-slate-400">{video.music_brief}</p>
          {video.music_path && <audio controls src={fileUrl(video.music_path)} className="mb-3 w-full" />}
          {["muzik_bekliyor", "hazir"].includes(video.status) && (
            <div className="flex flex-col gap-1">
              <input
                type="file"
                accept="audio/*"
                className="text-sm"
                onChange={(e) => {
                  const file = e.target.files?.[0];
                  e.target.value = "";
                  if (file) void act(() => api.upload(`/api/videos/${video.id}/music`, file));
                }}
              />
              <span className="text-xs text-slate-500">
                Şimdilik dosyayı sen atarsın; seçtiğin dosya onay sayılır. Kütüphaneden öneri Faz 4&apos;te.
              </span>
            </div>
          )}
        </Step>

        <Step n={4} title="Kontrol ekranı" state={stateOf("hazir")}>
          {wf && (
            <p className="mb-3 text-sm text-slate-300">
              {label(options.platforms, wf.platform)} · {label(options.durations, wf.duration_sec)} ·{" "}
              {label(options.languages, wf.language)} · {label(options.styles, wf.style)} · {wf.character_names.length} karakter ·{" "}
              {label(options.scene_modes, wf.scene_mode).split(" (")[0]} · {label(options.subtitle_styles, wf.subtitle_style)}
            </p>
          )}
          <p className="mb-3 text-sm text-slate-300">
            İşçi: Laptop · Tahmini süre: {formatMinutes(video.est_minutes)} · Tahmini maliyet: 0 TL
          </p>
          <div className="mb-3">
            <MissingList missing={startMissing} />
          </div>
          {video.status === "hazir" && (
            <div className="flex gap-2">
              <Button onClick={() => act(() => api.post(`/api/videos/${video.id}/start`))} disabled={video.missing.length > 0}>
                Üretimi başlat
              </Button>
              <Button variant="ghost" disabled title="Faz 7">
                Buluta gönder (Faz 7)
              </Button>
            </div>
          )}
        </Step>

        <Step n={5} title="Üretim" state={productionState}>
          <div className="mb-3 flex items-center gap-3">
            <Progress value={video.progress} />
            <span className="w-12 text-right text-sm">{Math.round(video.progress * 100)}%</span>
          </div>
          <div className="mb-3 flex flex-wrap gap-1.5">
            {scenes.map((s) => (
              <span
                key={s.id}
                className={`rounded px-2 py-0.5 text-xs ${s.status === "tamamlandi" ? "bg-emerald-500/20 text-emerald-300" : "bg-slate-800 text-slate-400"}`}
              >
                {s.order}
              </span>
            ))}
          </div>
          <div className="flex gap-2">
            {LIVE.has(video.status) && (
              <Button variant="ghost" onClick={() => act(() => api.post(`/api/videos/${video.id}/pause`))}>
                Duraklat
              </Button>
            )}
            {video.status === "duraklatildi" && (
              <Button onClick={() => act(() => api.post(`/api/videos/${video.id}/resume`))}>Devam et</Button>
            )}
            {[...LIVE, "duraklatildi"].includes(video.status) && (
              <Button variant="danger" onClick={() => act(() => api.post(`/api/videos/${video.id}/cancel`))}>
                İptal
              </Button>
            )}
          </div>
          {video.error && <p className="mt-2 text-sm text-rose-400">{video.error}</p>}
          <p className="mt-2 text-xs text-slate-500">Faz 1&apos;de üretim sahtedir: sahneler sırayla tamamlanır, video dosyası çıkmaz.</p>
        </Step>

        {video.status === "tamamlandi" && (
          <Card>
            <h2 className="mb-2 font-medium">Sonuç</h2>
            <p className="mb-3 break-all text-sm text-slate-300">{video.output_path}</p>
            <p className="mb-3 text-xs text-slate-500">Şimdilik klasörde yalnızca senaryo.txt var.</p>
            {hasDesktop && (
              <Button variant="ghost" onClick={() => void desktop()?.openPath(video.output_path)}>
                Klasörü aç
              </Button>
            )}
          </Card>
        )}
      </div>
    </>
  );
}
