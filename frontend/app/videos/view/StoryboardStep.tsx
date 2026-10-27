"use client";

import Link from "next/link";
import { useState } from "react";
import { Button, Progress } from "@/components/ui";
import { api, fileUrl } from "@/lib/api";
import type { Scene, Video, Workflow } from "@/lib/types";

type Act = (action: () => Promise<Video>) => Promise<void>;

const BUSY = new Set(["bekliyor", "uretiliyor"]);

function Spinner() {
  return <span className="h-5 w-5 animate-spin rounded-full border-2 border-slate-600 border-t-indigo-400" />;
}

function SceneImage({ scene, aspect, onZoom }: { scene: Scene; aspect: string; onZoom: (path: string) => void }) {
  const box = "relative flex items-center justify-center overflow-hidden rounded bg-slate-800 text-xs text-slate-500";
  if (scene.image_path) {
    return (
      <button className={box} style={{ aspectRatio: aspect }} onClick={() => onZoom(scene.image_path!)} title="Büyüt">
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img src={fileUrl(scene.image_path)} alt={`Sahne ${scene.order}`} loading="lazy" className="h-full w-full object-cover" />
        {BUSY.has(scene.image_status) && (
          <span className="absolute inset-0 flex items-center justify-center bg-black/50">
            <Spinner />
          </span>
        )}
      </button>
    );
  }
  return (
    <div className={box} style={{ aspectRatio: aspect }}>
      {scene.image_status === "uretiliyor" ? (
        <Spinner />
      ) : scene.image_status === "bekliyor" ? (
        "sırada"
      ) : scene.image_status === "hata" ? (
        <span className="px-2 text-center text-rose-400">üretilemedi</span>
      ) : (
        "görsel yok"
      )}
    </div>
  );
}

/** Otomatik görsel kontrolünün sonucu (backend image_check.py). Sorunsuz görselde bir şey yazmaz. */
function CheckNote({ scene }: { scene: Scene }) {
  const { image_check: check, image_note: note, image_tries: tries } = scene;
  if (check === "uyari") return <p className="text-xs text-rose-400">⚠ Kontrol: {note} Yeniden üretmeyi dene.</p>;
  if (check === "yeniden") return <p className="text-xs text-amber-400">Hata bulundu, yeniden çiziliyor ({tries}/2): {note}</p>;
  if (check === "kontrolsuz") return <p className="text-xs text-slate-500">Otomatik kontrol yapılamadı, göz at.</p>;
  if (check === "tamam" && tries > 0) return <p className="text-xs text-emerald-400">✓ {tries} kez otomatik düzeltildi</p>;
  return null;
}

function SceneCard({
  video,
  scene,
  aspect,
  fullVideo,
  editable,
  act,
  onZoom,
}: {
  video: Video;
  scene: Scene;
  aspect: string;
  fullVideo: boolean;
  editable: boolean;
  act: Act;
  onZoom: (path: string) => void;
}) {
  const [prompt, setPrompt] = useState(scene.image_prompt);
  const [open, setOpen] = useState(false);
  const busy = BUSY.has(scene.image_status);
  const base = `/api/videos/${video.id}/scenes/${scene.id}`;
  const changed = prompt.trim() !== scene.image_prompt;

  return (
    <div className="flex flex-col gap-2 rounded-md border border-slate-800 p-2">
      <SceneImage scene={scene} aspect={aspect} onZoom={onZoom} />
      <div className="flex min-w-0 items-center justify-between gap-2 text-xs whitespace-nowrap">
        <span className="shrink-0">Sahne {scene.order}</span>
        <select
          className="w-auto min-w-0 max-w-[65%] rounded bg-slate-800 px-1 py-0.5 text-xs disabled:opacity-60"
          value={scene.kind}
          disabled={!editable || fullVideo}
          title={fullVideo ? "Tam video modunda her sahne klip" : "Video: gerçek klip (yavaş). Kamera: görsel üzerinde hareket (hızlı)."}
          onChange={(e) => act(() => api.put(base, { kind: e.target.value }))}
        >
          <option value="video">video</option>
          <option value="kamera">kamera hareketi</option>
        </select>
      </div>
      {(scene.tag || scene.image_from > 0 || scene.shot) && (
        <p className="text-xs text-sky-400">
          {[scene.tag, scene.shot && SHOT_LABEL[scene.shot], scene.image_from > 0 && `sahne ${scene.image_from}'in görseli`]
            .filter(Boolean)
            .join(" · ")}
        </p>
      )}
      {scene.description && <p className="line-clamp-3 text-xs text-slate-500">{scene.description}</p>}
      {scene.image_status === "hata" && <p className="text-xs text-rose-400">{scene.image_error}</p>}
      <CheckNote scene={scene} />
      {editable && (
        <div className="mt-auto flex flex-col gap-1.5">
          {open && (
            <textarea
              rows={6}
              className="input text-xs"
              value={prompt}
              onChange={(e) => setPrompt(e.target.value)}
              placeholder="İngilizce görsel promptu"
            />
          )}
          <div className="flex flex-wrap gap-1.5">
            <button
              className="rounded border border-slate-700 px-2 py-1 text-xs hover:bg-slate-800 disabled:opacity-40"
              disabled={busy}
              onClick={() => act(() => api.post(`${base}/regenerate`, changed ? { image_prompt: prompt } : {}))}
            >
              {changed ? "Bu promptla üret" : "Yeniden üret"}
            </button>
            <button className="rounded px-2 py-1 text-xs text-slate-400 hover:bg-slate-800" onClick={() => setOpen(!open)}>
              {open ? "Promptu gizle" : "Prompt"}
            </button>
          </div>
        </div>
      )}
    </div>
  );
}

const SHOT_LABEL: Record<string, string> = { genis: "geniş plan", orta: "orta plan", yakin: "yakın plan" };

export default function StoryboardStep({ video, wf, aspect, act }: { video: Video; wf: Workflow | null; aspect: string; act: Act }) {
  const [zoom, setZoom] = useState<string | null>(null);
  const scenes = video.scenes ?? [];
  const ready = scenes.filter((s) => s.image_status === "hazir").length;
  const editable = ["storyboard_onayi", "gorsel_uretiliyor", "gorsel_hatasi"].includes(video.status);
  const allReady = scenes.length > 0 && ready === scenes.length;
  const failed = scenes.some((s) => s.image_status === "hata");
  const warned = scenes.filter((s) => s.image_check === "uyari").length;

  return (
    <>
      {video.status === "gorsel_uretiliyor" && (
        <div className="mb-4 flex flex-col gap-2">
          <div className="flex items-center gap-3">
            <Progress value={scenes.length ? ready / scenes.length : 0} />
            <span className="w-16 text-right text-sm whitespace-nowrap">
              {ready} / {scenes.length}
            </span>
          </div>
          <p className="text-xs text-slate-500">
            {scenes.some((s) => s.image_prompt)
              ? "Sahneler sırayla çiziliyor. İlk görselde ComfyUI açılır ve model yüklenir (1-2 dk), sonrakiler daha hızlı."
              : "Gemini sahne tariflerinden İngilizce görsel promptları yazıyor..."}
          </p>
        </div>
      )}
      {video.status === "gorsel_hatasi" && (
        <div className="mb-4 rounded-md border border-rose-800 bg-rose-950/40 px-4 py-3 text-sm text-rose-300">
          <p className="mb-2">{video.error || "Görseller üretilemedi."}</p>
          <div className="flex items-center gap-3">
            <Button onClick={() => act(() => api.post(`/api/videos/${video.id}/retry-images`))}>Tekrar dene</Button>
            <Link href="/api-settings/" className="text-xs text-rose-200 underline">
              Görsel motoru durumu
            </Link>
          </div>
        </div>
      )}

      {warned > 0 && (
        <p className="mb-3 text-sm text-rose-300">
          ⚠ {warned} görselde otomatik kontrol hata buldu (2 kez yeniden çizildi, düzelmedi). Kırmızı yazılı kartlara bak.
        </p>
      )}
      <div className="mb-3 grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-4">
        {scenes.map((s) => (
          <SceneCard
            key={`${s.id}-${s.image_prompt}`}
            video={video}
            scene={s}
            aspect={aspect}
            fullVideo={wf?.scene_mode === "tam"}
            editable={editable}
            act={act}
            onZoom={setZoom}
          />
        ))}
      </div>

      {editable && (
        <div className="flex flex-wrap items-center gap-2">
          {video.status === "storyboard_onayi" && (
            <Button
              disabled={!allReady}
              title={allReady ? "" : "Tüm sahne görselleri hazır olmalı"}
              onClick={() => act(() => api.post(`/api/videos/${video.id}/approve-storyboard`))}
            >
              Storyboard&apos;u onayla
            </Button>
          )}
          {video.status === "storyboard_onayi" && failed && (
            <Button variant="ghost" onClick={() => act(() => api.post(`/api/videos/${video.id}/retry-images`))}>
              Hatalıları yeniden üret
            </Button>
          )}
          <Button
            variant="ghost"
            onClick={() => {
              if (confirm("Hikayeye dönülsün mü? Hikayeyi yeniden onaylayınca görseller baştan üretilir.")) {
                void act(() => api.post(`/api/videos/${video.id}/back-to-story`));
              }
            }}
          >
            Hikayeye geri dön
          </Button>
        </div>
      )}

      {zoom && (
        <button className="fixed inset-0 z-50 flex items-center justify-center bg-black/85 p-8" onClick={() => setZoom(null)}>
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img src={fileUrl(zoom)} alt="" className="max-h-full max-w-full rounded" />
        </button>
      )}
    </>
  );
}
