"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useState, type ReactNode } from "react";
import { Button, Card, ErrorText, MissingList, PageHeader, StatusBadge } from "@/components/ui";
import { api, formatMinutes, formatSeconds, getOptions, outputUrl } from "@/lib/api";
import { desktop, useHasDesktop } from "@/lib/desktop";
import type { Options, SettingsView, Video, Workflow } from "@/lib/types";
import { useLoad } from "@/lib/useLoad";
import MusicStep from "./MusicStep";
import ProductionStep from "./ProductionStep";
import StoryboardStep from "./StoryboardStep";
import StoryStep from "./StoryStep";

const ORDER = ["hikaye_onayi", "storyboard_onayi", "muzik_bekliyor", "hazir", "kuyrukta", "uretiliyor", "tamamlandi"];
const STORY = new Set(["hikaye_yaziliyor", "hikaye_hatasi", "hikaye_onayi"]);
const STORYBOARD = new Set(["gorsel_uretiliyor", "gorsel_hatasi", "storyboard_onayi"]);
const PRODUCING = new Set(["kuyrukta", "uretiliyor"]);
const LIVE = new Set([...PRODUCING, "buluta_gonderildi", "hikaye_yaziliyor", "gorsel_uretiliyor"]);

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
  const router = useRouter();
  const [polling, setPolling] = useState(false);
  const { data: video, setData: setVideo, reload } = useLoad<Video>(id ? `/api/videos/${id}` : null, polling ? 1500 : undefined);
  const { data: wf } = useLoad<Workflow>(video ? `/api/workflows/${video.workflow_id}` : null);
  const [options, setOptions] = useState<Options | null>(null);
  const { data: settings } = useLoad<SettingsView>("/api/settings");
  const [error, setError] = useState<string | null>(null);
  const hasDesktop = useHasDesktop();

  useEffect(() => {
    void getOptions().then(setOptions);
  }, []);

  const live = Boolean(
    video &&
      (LIVE.has(video.status) ||
        (["muzik_bekliyor", "hazir"].includes(video.status) && !video.music_brief) ||
        (video.status === "storyboard_onayi" && video.scenes?.some((s) => ["bekliyor", "uretiliyor"].includes(s.image_status)))),
  );
  if (live !== polling) setPolling(live);

  if (!id) return <p className="text-sm text-slate-400">Video seçilmedi.</p>;
  if (!video || !options) return <p className="text-sm text-slate-400">Yükleniyor...</p>;

  const act = async (action: () => Promise<Video>) => {
    try {
      setError(null);
      setVideo(await action());
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
      await reload();
    }
  };

  const idx = ORDER.indexOf(
    STORY.has(video.status) ? "hikaye_onayi" : STORYBOARD.has(video.status) ? "storyboard_onayi" : video.status,
  );
  const stateOf = (status: string): "done" | "active" | "later" => {
    const s = ORDER.indexOf(status);
    if (idx < 0) return s <= ORDER.indexOf("uretiliyor") ? "done" : "later";
    return s < idx ? "done" : s === idx ? "active" : "later";
  };
  const productionState: "done" | "active" | "later" =
    video.status === "tamamlandi"
      ? "done"
      : ["kuyrukta", "uretiliyor", "buluta_gonderildi", "duraklatildi", "yarim_kaldi", "iptal", "hata"].includes(video.status)
        ? "active"
        : "later";
  const scenes = video.scenes ?? [];
  const sceneAspect = (options.platforms.find((p) => p.value === wf?.platform)?.aspect ?? "9:16").replace(":", " / ");
  const startMissing = video.missing.filter((m) => !["story_approved", "storyboard_approved"].includes(m.field));

  return (
    <>
      <PageHeader title={video.topic || "(konu yok)"}>
        <StatusBadge status={video.status} label={video.status_label} />
        {!["uretiliyor", "buluta_gonderildi"].includes(video.status) && (
          <Button
            variant="danger"
            onClick={async () => {
              if (!confirm(`"${video.topic || video.title}" silinsin mi? Masaüstündeki çıktı klasörü silinmez.`)) return;
              try {
                await api.del(`/api/videos/${video.id}`);
                router.push("/dashboard/");
              } catch (e) {
                setError(e instanceof Error ? e.message : String(e));
              }
            }}
          >
            Videoyu sil
          </Button>
        )}
      </PageHeader>
      <p className="-mt-4 mb-6 text-sm text-slate-400">
        {video.workflow_name}
        {video.story_mode === "manuel" && " · kendi hikayen"}
        {video.story_mode === "senaryo" && " · hazır senaryo"}
      </p>
      <ErrorText error={error} />

      <div className="mt-2 flex max-w-5xl flex-col gap-4">
        <Step n={1} title="Hikaye onayı (Onay 1)" state={stateOf("hikaye_onayi")}>
          <StoryStep key={`${video.status}-${video.updated_at}`} video={video} wf={wf} act={act} />
        </Step>

        <Step n={2} title="Storyboard onayı (Onay 2)" state={stateOf("storyboard_onayi")}>
          <StoryboardStep video={video} wf={wf} aspect={sceneAspect} act={act} />
        </Step>

        <Step n={3} title="Müzik onayı" state={stateOf("muzik_bekliyor")}>
          <MusicStep video={video} options={options} act={act} />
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
            Müzik: {video.music_approved ? (video.music_track?.title ?? "elle atanan dosya") : "onay bekliyor"}
            {video.status === "hazir" ? (
              <>
                {" "}
                · Laptop: {formatMinutes(video.laptop_est_minutes)} · 0 TL · Bulut: {formatMinutes(video.cloud_est_minutes)} ·{" "}
                {video.cloud_est_cost_tl.toFixed(2)} TL
              </>
            ) : (
              <>
                {" "}
                · İşçi: {video.worker === "runpod" ? "RunPod" : "Laptop"} · Tahmini süre: {formatMinutes(video.est_minutes)} ·
                Tahmini maliyet: {video.est_cost_tl.toFixed(2)} TL
              </>
            )}
          </p>
          {video.status === "hazir" && video.cloud_warn && (
            <p className="mb-3 text-sm text-amber-200">
              Bu ay bulut harcaması {(video.month_cloud_cost_tl ?? 0).toFixed(2)} TL, uyarı eşiği {(video.cloud_warn_tl ?? 0).toFixed(2)} TL.
              Gönderim yine açık.
            </p>
          )}
          <div className="mb-3">
            <MissingList missing={startMissing} />
          </div>
          {video.status === "hazir" && (
            <div className="flex flex-col gap-2">
              <div className="flex gap-2">
                <Button onClick={() => act(() => api.post(`/api/videos/${video.id}/start`))} disabled={video.missing.length > 0}>
                  Üretimi başlat
                </Button>
                <Button
                  variant="ghost"
                  disabled={video.missing.length > 0 || !settings?.secret_set.runpod_api_key || !settings.values.runpod_endpoint_id}
                  title="Bu video baştan sona RunPod'da üretilir"
                  onClick={() => act(() => api.post(`/api/videos/${video.id}/cloud`))}
                >
                  Buluta gönder
                </Button>
              </div>
              <p className="text-xs text-slate-500">
                Buluta gönderince video baştan sona RunPod&apos;da biter. Kapanma, hata veya meşguliyet işi kendiliğinden taşımaz.
                Anahtar veya endpoint yoksa düğme kapalıdır; API / Motor Ayarları&apos;ndan yazılır.
              </p>
            </div>
          )}
        </Step>

        <Step n={5} title="Üretim" state={productionState}>
          <ProductionStep video={video} options={options} act={act} />
        </Step>

        {video.status === "tamamlandi" && (
          <Card>
            <h2 className="mb-3 font-medium">Sonuç</h2>
            <div className="flex flex-wrap gap-5">
              <video
                controls
                src={outputUrl(video.id, "final.mp4", video.updated_at)}
                poster={outputUrl(video.id, "kapak.jpg", video.updated_at)}
                className="max-h-[70vh] rounded-md bg-black"
                style={{ aspectRatio: sceneAspect, width: sceneAspect.startsWith("9") ? 320 : 560 }}
              />
              <div className="flex min-w-60 flex-1 flex-col gap-3">
                <p className="text-sm text-slate-300">
                  {formatSeconds(video.duration_sec)} · {scenes.length} sahne · {label(options.subtitle_styles, wf?.subtitle_style ?? null)}
                  {video.worker === "runpod" ? ` · bulut ${video.actual_cost_tl.toFixed(2)} TL` : ""}
                </p>
                {video.publish_text && (
                  <div>
                    <div className="mb-1 flex items-center justify-between text-xs text-slate-400">
                      Başlık, açıklama, etiketler
                      <button className="text-indigo-300 hover:underline" onClick={() => void navigator.clipboard.writeText(video.publish_text)}>
                        Kopyala
                      </button>
                    </div>
                    <pre className="whitespace-pre-wrap rounded-md bg-slate-950 p-3 font-sans text-sm text-slate-300">{video.publish_text}</pre>
                  </div>
                )}
                <p className="break-all text-xs text-slate-500">{video.output_path}</p>
                <div className="flex gap-2">
                  {hasDesktop && (
                    <Button variant="ghost" onClick={() => void desktop()?.openPath(video.output_path)}>
                      Klasörü aç
                    </Button>
                  )}
                  <a className="text-sm text-indigo-300 hover:underline" href={outputUrl(video.id, "altyazi.srt")} download>
                    altyazi.srt
                  </a>
                </div>
              </div>
            </div>
          </Card>
        )}
      </div>
    </>
  );
}
