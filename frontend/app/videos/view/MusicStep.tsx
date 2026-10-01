"use client";

import { useState } from "react";
import { Button } from "@/components/ui";
import { api, fileUrl, formatSeconds } from "@/lib/api";
import type { MusicTrack, Options, Video } from "@/lib/types";
import { useLoad } from "@/lib/useLoad";

const MUSIC_STATUSES = new Set(["muzik_bekliyor", "hazir"]);

function TrackLine({ track, options }: { track: MusicTrack; options: Options }) {
  const label = (list: { value: string; label: string }[], v: string) => list.find((o) => o.value === v)?.label;
  const tags = [label(options.music_moods, track.mood), label(options.music_tempos, track.tempo), track.genre].filter(Boolean);
  return (
    <div className="flex flex-col gap-2">
      <div className="text-sm">
        <span className="font-medium">{track.title}</span>
        <span className="ml-2 text-xs text-slate-400">
          {tags.join(" · ")} · {formatSeconds(track.duration_sec)}
        </span>
      </div>
      <audio controls preload="none" src={fileUrl(track.path)} className="h-9 w-full" />
    </div>
  );
}

export default function MusicStep({
  video,
  options,
  act,
}: {
  video: Video;
  options: Options;
  act: (action: () => Promise<Video>) => Promise<void>;
}) {
  const editable = MUSIC_STATUSES.has(video.status);
  const { data: tracks } = useLoad<MusicTrack[]>(editable ? "/api/music" : null);
  const [pick, setPick] = useState<number | "">("");
  const approve = (trackId: number) => act(() => api.post(`/api/videos/${video.id}/music/approve`, { track_id: trackId }));
  const suggested = video.music_suggested;
  const picked = tracks?.find((t) => t.id === pick);
  const writing = video.status === "muzik_bekliyor" && !video.music_brief;

  return (
    <div className="flex flex-col gap-4">
      {writing ? (
        <p className="text-sm text-indigo-300">Müzik tarifi yazılıyor...</p>
      ) : (
        video.music_brief && <p className="whitespace-pre-line text-sm text-slate-300">{video.music_brief}</p>
      )}

      {video.music_approved && video.music_path && (
        <div className="rounded-md border border-emerald-800 bg-emerald-950/30 p-3">
          <div className="mb-2 text-xs text-emerald-300">Onaylı müzik</div>
          {video.music_track ? (
            <TrackLine track={video.music_track} options={options} />
          ) : (
            <>
              <div className="mb-2 text-sm">Bu videoya elle atanan dosya</div>
              <audio controls preload="none" src={fileUrl(video.music_path)} className="h-9 w-full" />
            </>
          )}
        </div>
      )}

      {editable && !writing && (
        <>
          {suggested && suggested.id !== video.music_track_id && (
            <div className="rounded-md border border-slate-700 p-3">
              <div className="mb-2 text-xs text-amber-300">Kütüphaneden öneri</div>
              <TrackLine track={suggested} options={options} />
              <Button className="mt-3" onClick={() => approve(suggested.id)}>
                Öneriyi onayla
              </Button>
            </div>
          )}
          {!suggested && tracks?.length === 0 && (
            <p className="text-sm text-slate-400">Müzik kütüphanesi boş. Kütüphaneye parça ekle veya bu videoya bir dosya ata.</p>
          )}

          {Boolean(tracks?.length) && (
            <div className="flex flex-col gap-2">
              <div className="text-xs text-slate-400">Kütüphaneden başka parça</div>
              <div className="flex gap-2">
                <select className="input flex-1" value={pick} onChange={(e) => setPick(e.target.value ? Number(e.target.value) : "")}>
                  <option value="">Parça seç</option>
                  {tracks!.map((t) => (
                    <option key={t.id} value={t.id}>
                      {t.title}
                      {t.mood ? ` · ${options.music_moods.find((o) => o.value === t.mood)?.label ?? t.mood}` : ""}
                    </option>
                  ))}
                </select>
                <Button variant="ghost" disabled={!picked} onClick={() => picked && approve(picked.id)}>
                  Bunu onayla
                </Button>
              </div>
              {picked && <audio controls preload="none" src={fileUrl(picked.path)} className="h-9 w-full" />}
            </div>
          )}

          <div className="flex flex-wrap items-center gap-3">
            <label className="text-xs text-slate-400">
              Bu videoya kendi dosyamı ata:{" "}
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
            </label>
            <Button variant="ghost" className="ml-auto" onClick={() => act(() => api.post(`/api/videos/${video.id}/music/rebrief`))}>
              Tarifi yeniden yaz
            </Button>
          </div>
          <p className="text-xs text-slate-500">Müzik onaylanmadan üretim başlamaz. Konuşma sırasında müzik kendiliğinden kısılır.</p>
        </>
      )}
    </div>
  );
}
