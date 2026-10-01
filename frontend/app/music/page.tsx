"use client";

import { useEffect, useState } from "react";
import { Button, Card, ErrorText, Field, PageHeader } from "@/components/ui";
import { api, fileUrl, formatSeconds, getOptions } from "@/lib/api";
import type { MusicTrack, Options } from "@/lib/types";
import { useLoad } from "@/lib/useLoad";

type Tags = { title: string; mood: string; tempo: string; genre: string };

function TagInputs({ tags, set, options }: { tags: Tags; set: (t: Tags) => void; options: Options }) {
  return (
    <>
      <select className="input" value={tags.mood} onChange={(e) => set({ ...tags, mood: e.target.value })}>
        <option value="">Duygu seç</option>
        {options.music_moods.map((o) => (
          <option key={o.value} value={o.value}>
            {o.label}
          </option>
        ))}
      </select>
      <select className="input" value={tags.tempo} onChange={(e) => set({ ...tags, tempo: e.target.value })}>
        <option value="">Tempo seç</option>
        {options.music_tempos.map((o) => (
          <option key={o.value} value={o.value}>
            {o.label}
          </option>
        ))}
      </select>
      <input
        className="input"
        placeholder="Tür / enstrüman (ör. piyano, ukulele)"
        value={tags.genre}
        onChange={(e) => set({ ...tags, genre: e.target.value })}
      />
    </>
  );
}

function TrackRow({ track, options, onChange }: { track: MusicTrack; options: Options; onChange: () => void }) {
  const [tags, setTags] = useState<Tags>({ title: track.title, mood: track.mood, tempo: track.tempo, genre: track.genre });
  const [error, setError] = useState<string | null>(null);
  const dirty = tags.title !== track.title || tags.mood !== track.mood || tags.tempo !== track.tempo || tags.genre !== track.genre;

  const run = async (action: () => Promise<unknown>) => {
    try {
      setError(null);
      await action();
      onChange();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  };

  return (
    <Card className="flex flex-col gap-3">
      <div className="grid grid-cols-[2fr_1fr_1fr_2fr] gap-3">
        <input className="input" value={tags.title} onChange={(e) => setTags({ ...tags, title: e.target.value })} />
        <TagInputs tags={tags} set={setTags} options={options} />
      </div>
      <div className="flex items-center gap-3">
        <audio controls preload="none" src={fileUrl(track.path)} className="h-9 flex-1" />
        <span className="w-14 text-right text-xs text-slate-500">{formatSeconds(track.duration_sec)}</span>
        <span className="w-24 text-xs text-slate-500">{track.used_by ? `${track.used_by} videoda` : "kullanılmadı"}</span>
        <Button variant="ghost" disabled={!dirty} onClick={() => run(() => api.put(`/api/music/${track.id}`, tags))}>
          Kaydet
        </Button>
        <Button
          variant="danger"
          onClick={() => confirm(`"${track.title}" silinsin mi?`) && run(() => api.del(`/api/music/${track.id}`))}
        >
          Sil
        </Button>
      </div>
      <ErrorText error={error} />
    </Card>
  );
}

export default function MusicPage() {
  const { data: tracks, reload } = useLoad<MusicTrack[]>("/api/music");
  const [options, setOptions] = useState<Options | null>(null);
  const [file, setFile] = useState<File | null>(null);
  const [tags, setTags] = useState<Tags>({ title: "", mood: "", tempo: "", genre: "" });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    void getOptions().then(setOptions);
  }, []);

  const upload = async () => {
    if (!file) return;
    setBusy(true);
    setError(null);
    try {
      await api.upload("/api/music", file, tags);
      setFile(null);
      setTags({ title: "", mood: "", tempo: "", genre: "" });
      await reload();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <PageHeader title="Müzik Kütüphanesi" />
      <p className="-mt-4 mb-6 max-w-3xl text-sm text-slate-400">
        Sistem her video için müziği tarif eder ve buradaki etiketlere bakarak bir parça önerir; sen onaylarsın. Müzik yapay zekayla
        üretilmez. Yalnızca ticari kullanım izni olan parçalar ekle (ör. YouTube Ses Kitaplığı, Pixabay Music).
      </p>

      {options && (
        <Card className="mb-6 flex max-w-5xl flex-col gap-4">
          <div className="text-sm font-medium">Parça ekle</div>
          <div className="grid grid-cols-[2fr_1fr_1fr_2fr] gap-3">
            <Field label="Dosya">
              <input
                type="file"
                accept="audio/*"
                className="text-sm"
                onChange={(e) => {
                  const f = e.target.files?.[0] ?? null;
                  setFile(f);
                  if (f && !tags.title) setTags({ ...tags, title: f.name.replace(/\.[^.]+$/, "") });
                }}
              />
            </Field>
            <div className="col-span-3 grid grid-cols-3 items-end gap-3">
              <TagInputs tags={tags} set={setTags} options={options} />
            </div>
          </div>
          <div className="flex items-center gap-3">
            <input
              className="input max-w-sm"
              placeholder="Parça adı"
              value={tags.title}
              onChange={(e) => setTags({ ...tags, title: e.target.value })}
            />
            <Button disabled={!file || busy} onClick={upload}>
              {busy ? "Yükleniyor..." : "Kütüphaneye ekle"}
            </Button>
            <span className="text-xs text-slate-500">Duygu ve tempo etiketi öneriyi doğrudan etkiler.</span>
          </div>
          <ErrorText error={error} />
        </Card>
      )}

      {tracks?.length === 0 && (
        <Card className="max-w-5xl text-sm text-slate-400">
          Kütüphane boş. Parça eklemezsen her videoda müzik dosyasını elle atarsın.
        </Card>
      )}
      <div className="flex max-w-5xl flex-col gap-3">
        {options && tracks?.map((t) => <TrackRow key={`${t.id}-${t.title}-${t.mood}-${t.tempo}-${t.genre}`} track={t} options={options} onChange={reload} />)}
      </div>
    </>
  );
}
