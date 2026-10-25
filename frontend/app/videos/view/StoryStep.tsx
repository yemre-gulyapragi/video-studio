"use client";

import Link from "next/link";
import { useState } from "react";
import { Button, Field } from "@/components/ui";
import { api } from "@/lib/api";
import type { Scene, SceneFields, Video, Workflow } from "@/lib/types";

const SECONDS_PER_SCENE = 7;
const SECONDS_PER_SHOT = 5;
const WORDS_PER_SECOND: Record<string, number> = { en: 2.5, tr: 2 };
const SLOW_WORDS_PER_SECOND: Record<string, number> = { A1: 1.5, A2: 1.8, B1: 2.1 };

type Draft = { title: string; story_summary: string; scenes: SceneFields[] };
type Act = (action: () => Promise<Video>) => Promise<void>;

const EMPTY_SCENE: SceneFields = {
  setting: "",
  description: "",
  speaker_character_id: null,
  line: "",
  emotion: "",
  camera: "",
  kind: "kamera",
  image_from: 0,
  shot: "",
  tag: "",
  motion: "",
  sfx: "",
};

const toDraft = (video: Video): Draft => ({
  title: video.title,
  story_summary: video.story_summary,
  scenes: (video.scenes ?? []).map((s) => ({
    id: s.id,
    setting: s.setting,
    description: s.description,
    speaker_character_id: s.speaker_character_id,
    line: s.line,
    emotion: s.emotion,
    camera: s.camera,
    kind: s.kind,
    image_from: s.image_from,
    shot: s.shot,
    tag: s.tag,
    motion: s.motion,
    sfx: s.sfx,
  })),
});

const wordCount = (text: string) => text.trim().split(/\s+/).filter(Boolean).length;

/** Onay 1. Video her değiştiğinde (updated_at) yeniden kurulması için anahtarla kullanılır. */
export default function StoryStep({ video, wf, act }: { video: Video; wf: Workflow | null; act: Act }) {
  if (video.status === "hikaye_yaziliyor") return <Writing video={video} />;
  if (video.status === "hikaye_hatasi") return <Failed video={video} act={act} />;
  if (video.status === "hikaye_onayi") return <Editor video={video} wf={wf} act={act} />;
  return <ReadOnly video={video} />;
}

function Writing({ video }: { video: Video }) {
  return (
    <div className="flex items-start gap-3 text-sm text-slate-300">
      <span className="mt-1 h-3 w-3 shrink-0 animate-pulse rounded-full bg-indigo-400" />
      <div>
        <p>
          {video.story_mode === "senaryo"
            ? "Senaryo içe aktarılıyor..."
            : video.story_mode === "manuel"
              ? "Hikayen sahnelere bölünüyor..."
              : "Gemini hikayeyi yazıyor..."}
        </p>
        {video.story_note && <p className="mt-1 text-slate-400">Not: {video.story_note}</p>}
        <p className="mt-1 text-xs text-slate-500">
          Genelde 10-60 saniye sürer. Gemini yoğunsa birkaç kez bekleyip tekrar dener. Sırada başka konular varsa onlar tek
          tek yazılır.
        </p>
      </div>
    </div>
  );
}

function Failed({ video, act }: { video: Video; act: Act }) {
  const keyProblem = /anahtar/i.test(video.error);
  return (
    <div className="flex flex-col gap-3">
      <div className="rounded-md border border-rose-800 bg-rose-950/40 px-4 py-3 text-sm text-rose-300">{video.error}</div>
      <div className="flex items-center gap-3">
        <Button onClick={() => act(() => api.post(`/api/videos/${video.id}/rewrite`, { note: video.story_note }))}>
          Yeniden dene
        </Button>
        {keyProblem && (
          <Link href="/api-settings/" className="text-sm text-indigo-300 hover:underline">
            API / Motor Ayarları
          </Link>
        )}
      </div>
    </div>
  );
}

function ReadOnly({ video }: { video: Video }) {
  return (
    <div className="flex flex-col gap-2 text-sm">
      <div className="font-medium">{video.title || video.topic}</div>
      {video.story_summary && <p className="text-slate-400">{video.story_summary}</p>}
      <ol className="mt-1 flex max-h-64 flex-col gap-1 overflow-auto text-slate-400">
        {(video.scenes ?? []).map((s: Scene) => (
          <li key={s.id}>
            <span className="text-slate-500">{s.order}.</span> {s.line ? `${s.speaker_name}: "${s.line}"` : s.description}
          </li>
        ))}
      </ol>
    </div>
  );
}

function Editor({ video, wf, act }: { video: Video; wf: Workflow | null; act: Act }) {
  const [draft, setDraft] = useState<Draft>(() => toDraft(video));
  const [dirty, setDirty] = useState(false);
  const [note, setNote] = useState("");

  const fullVideo = wf?.scene_mode === "tam";
  const shotMode = wf?.scene_mode === "cekim";
  const seconds = shotMode ? SECONDS_PER_SHOT : SECONDS_PER_SCENE;
  const wps =
    wf?.content_type === "ingilizce"
      ? (SLOW_WORDS_PER_SECOND[wf.english_level] ?? 1.8)
      : (WORDS_PER_SECOND[wf?.language ?? ""] ?? 2);
  const maxWords = Math.round(seconds * wps);
  const characters = (wf?.character_ids ?? []).map((id, i) => ({ id, name: wf?.character_names[i] ?? "" }));
  const unassigned = wf?.narrator_mode === "ayri" ? "Anlatıcı" : "Anlatıcı yok";
  const videoCount = draft.scenes.filter((s) => s.kind === "video").length;
  const imported = video.story_mode === "senaryo";

  const update = (patch: Partial<Draft>) => {
    setDraft((d) => ({ ...d, ...patch }));
    setDirty(true);
  };
  const updateScene = (i: number, patch: Partial<SceneFields>) =>
    update({ scenes: draft.scenes.map((s, j) => (j === i ? { ...s, ...patch } : s)) });
  const moveScene = (i: number, delta: number) => {
    const scenes = [...draft.scenes];
    [scenes[i], scenes[i + delta]] = [scenes[i + delta], scenes[i]];
    update({ scenes });
  };

  const save = () => api.put<Video>(`/api/videos/${video.id}/story`, draft);
  const saveThen = (next: () => Promise<Video>) => async () => {
    if (dirty) await save();
    return next();
  };

  return (
    <div className="flex flex-col gap-4">
      <div className="grid grid-cols-1 gap-3 lg:grid-cols-2">
        <Field label="Başlık">
          <input className="input" value={draft.title} onChange={(e) => update({ title: e.target.value })} />
        </Field>
        <Field label="Özet">
          <input className="input" value={draft.story_summary} onChange={(e) => update({ story_summary: e.target.value })} />
        </Field>
      </div>

      <p className="text-xs text-slate-500">
        {draft.scenes.length} sahne · yaklaşık {draft.scenes.length * seconds} sn (hedef {wf?.duration_sec ?? "?"} sn)
        {shotMode
          ? ` · ${draft.scenes.filter((s) => !s.image_from).length} yeni görsel · ${videoCount} hareketli çekim`
          : ` · ${videoCount} video, ${draft.scenes.length - videoCount} kamera hareketi`}
        {video.story_model && ` · yazan: ${video.story_model}`}
      </p>

      <div className="flex flex-col gap-3">
        {draft.scenes.map((s, i) => {
          const words = wordCount(s.line);
          return (
            <div key={i} className="flex flex-col gap-2 rounded-md border border-slate-800 p-3">
              <div className="flex items-center gap-2 text-xs">
                <span className="font-medium text-slate-300">Sahne {i + 1}</span>
                {(s.tag || s.image_from > 0) && (
                  <span className="text-sky-400">{[s.tag, s.image_from > 0 && "önceki görselden"].filter(Boolean).join(" · ")}</span>
                )}
                <select
                  className="input w-auto! py-1! text-xs"
                  value={s.kind}
                  disabled={fullVideo}
                  title={fullVideo ? "Tam video modunda her sahne gerçek klip" : undefined}
                  onChange={(e) => updateScene(i, { kind: e.target.value as SceneFields["kind"] })}
                >
                  <option value="video">video</option>
                  <option value="kamera">kamera hareketi</option>
                </select>
                <div className="ml-auto flex gap-1">
                  <IconButton label="Yukarı" disabled={i === 0} onClick={() => moveScene(i, -1)}>
                    ↑
                  </IconButton>
                  <IconButton label="Aşağı" disabled={i === draft.scenes.length - 1} onClick={() => moveScene(i, 1)}>
                    ↓
                  </IconButton>
                  <IconButton
                    label="Sil"
                    disabled={draft.scenes.length <= 1}
                    onClick={() => update({ scenes: draft.scenes.filter((_, j) => j !== i) })}
                  >
                    ✕
                  </IconButton>
                </div>
              </div>
              <div className="grid grid-cols-[180px_1fr] gap-2">
                <select
                  className="input text-sm"
                  value={s.speaker_character_id ?? ""}
                  onChange={(e) => updateScene(i, { speaker_character_id: e.target.value ? Number(e.target.value) : null })}
                >
                  <option value="">{unassigned}</option>
                  {characters.map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.name}
                    </option>
                  ))}
                </select>
                <div className="flex flex-col gap-1">
                  <textarea
                    rows={2}
                    className="input text-sm"
                    placeholder="Replik veya anlatım (boşsa konuşma yok)"
                    value={s.line}
                    onChange={(e) => updateScene(i, { line: e.target.value })}
                  />
                  {words > maxWords && (
                    <span className="text-xs text-amber-400">
                      {words} kelime; {seconds} sn için en fazla {maxWords} önerilir.
                    </span>
                  )}
                </div>
              </div>
              <textarea
                rows={2}
                className="input text-sm"
                placeholder="Görsel: kameranın gördüğü an"
                value={s.description}
                onChange={(e) => updateScene(i, { description: e.target.value })}
              />
              <div className="grid grid-cols-3 gap-2">
                <input className="input text-sm" placeholder="Ortam" value={s.setting} onChange={(e) => updateScene(i, { setting: e.target.value })} />
                <input className="input text-sm" placeholder="Duygu" value={s.emotion} onChange={(e) => updateScene(i, { emotion: e.target.value })} />
                <input className="input text-sm" placeholder="Kamera" value={s.camera} onChange={(e) => updateScene(i, { camera: e.target.value })} />
              </div>
              <input
                className="input text-sm"
                placeholder='Hareket (İngilizce, ör. "waves and smiles")'
                value={s.motion}
                onChange={(e) => updateScene(i, { motion: e.target.value })}
              />
            </div>
          );
        })}
        <div>
          <Button
            variant="ghost"
            onClick={() => update({ scenes: [...draft.scenes, { ...EMPTY_SCENE, kind: fullVideo ? "video" : "kamera" }] })}
          >
            + Sahne ekle
          </Button>
        </div>
      </div>

      <p className="text-xs text-slate-500">
        Telegram botu ayarlıysa aynı onay, laptop açıkken bota da düşer. Storyboard ve müzik bottan yapılmaz.
      </p>
      <div className="flex flex-wrap gap-2 border-t border-slate-800 pt-4">
        <Button variant="ghost" disabled={!dirty} onClick={() => act(save)}>
          Düzenlemeyi kaydet
        </Button>
        <Button
          variant="ghost"
          onClick={() => act(saveThen(() => api.post(`/api/videos/${video.id}/rewrite`, { note: "" })))}
        >
          {imported ? "Senaryoyu baştan yükle" : "Baştan yeniden yazdır"}
        </Button>
        <Button
          className="ml-auto"
          onClick={() => act(saveThen(() => api.post(`/api/videos/${video.id}/approve-story`)))}
        >
          Hikayeyi onayla
        </Button>
      </div>

      {!imported && (
        <div className="flex gap-2">
          <input
            className="input"
            placeholder='Not ekleyip yeniden yazdır: ör. "sonu daha komik olsun", "3. sahnede Mia şaşırsın"'
            value={note}
            onChange={(e) => setNote(e.target.value)}
          />
          <Button
            variant="ghost"
            className="shrink-0"
            disabled={!note.trim()}
            onClick={() => act(saveThen(() => api.post(`/api/videos/${video.id}/rewrite`, { note })))}
          >
            Notla yeniden yazdır
          </Button>
        </div>
      )}
    </div>
  );
}

function IconButton({
  label,
  disabled,
  onClick,
  children,
}: {
  label: string;
  disabled?: boolean;
  onClick: () => void;
  children: string;
}) {
  return (
    <button
      type="button"
      title={label}
      aria-label={label}
      disabled={disabled}
      onClick={onClick}
      className="h-7 w-7 rounded border border-slate-700 text-slate-300 hover:bg-slate-800 disabled:opacity-30"
    >
      {children}
    </button>
  );
}
