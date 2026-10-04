"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useState } from "react";
import { Button, Card, ErrorText, Field, PageHeader, Progress } from "@/components/ui";
import { api, fileUrl } from "@/lib/api";
import type { Character } from "@/lib/types";

type Form = Pick<Character, "name" | "personality" | "description" | "creation_method">;

function VoicePreview({ characterId }: { characterId: number }) {
  const [language, setLanguage] = useState("tr");
  const [busy, setBusy] = useState(false);
  const [src, setSrc] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const listen = async () => {
    setBusy(true);
    setError(null);
    try {
      const r = await api.post<{ path: string }>(`/api/characters/${characterId}/voice-preview`, { language });
      setSrc(`${fileUrl(r.path)}?t=${Date.now()}`);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="flex flex-col gap-2 rounded-md border border-slate-800 p-3">
      <div className="flex items-center gap-2">
        <select className="input w-32" value={language} onChange={(e) => setLanguage(e.target.value)} disabled={busy}>
          <option value="tr">Türkçe</option>
          <option value="en">İngilizce</option>
        </select>
        <Button variant="ghost" onClick={listen} disabled={busy}>
          {busy ? "Okutuluyor (~30 sn)..." : "Klonlanan sesi dene"}
        </Button>
      </div>
      {src && <audio controls autoPlay src={src} className="w-full" />}
      <ErrorText error={error} />
    </div>
  );
}
function LoraCard({ character, run }: { character: Character; run: (action: () => Promise<Character>) => Promise<unknown> }) {
  const status = character.lora_status;
  const training = status === "egitiliyor";
  const est = character.lora_estimate;
  const train = () => {
    const note = status === "hazir" ? "Var olan LoRA yenisiyle değişir. " : "";
    if (!confirm(`${note}LoRA bulutta eğitilir (RunPod, ücretli): yaklaşık ${est.minutes} dk, tahmini ${est.cost_tl.toFixed(2)} TL. Başlatılsın mı?`)) return;
    void run(() => api.post<Character>(`/api/characters/${character.id}/lora`));
  };
  const remove = () => {
    const text = training ? "Süren eğitim iptal edilsin mi? Başlamışsa geçen süre faturalanır." : "LoRA silinsin mi?";
    if (confirm(text)) void run(() => api.del<Character>(`/api/characters/${character.id}/lora`));
  };
  return (
    <Card className="flex flex-col gap-3">
      <div className="text-sm text-slate-300">
        LoRA (isteğe bağlı){status === "hazir" && <span className="text-emerald-300"> · hazır</span>}
        {training && <span className="text-violet-300"> · bulutta eğitiliyor</span>}
      </div>
      {training && (
        <div className="flex items-center gap-3">
          <Progress value={character.lora_progress ?? 0} />
          <span className="w-12 text-right text-sm">{Math.round((character.lora_progress ?? 0) * 100)}%</span>
        </div>
      )}
      {status === "hata" && <p className="text-sm text-rose-400">{character.lora_error}</p>}
      <div className="flex flex-wrap gap-2">
        {!training && (
          <Button onClick={train} disabled={character.images.length === 0}>
            {status === "hazir" ? "Yeniden eğit" : "LoRA eğit"} (bulut, ~{est.cost_tl.toFixed(2)} TL)
          </Button>
        )}
        {(training || status === "hazir") && (
          <Button variant="danger" onClick={remove}>
            {training ? "Eğitimi iptal et" : "LoRA'yı sil"}
          </Button>
        )}
      </div>
      <p className="text-xs text-slate-500">
        Referans görsellerden bir kere eğitilir ve sahne görsellerinde karakteri en tutarlı tutan yoldur. Hazır olunca sahne
        görselleri IP-Adapter yerine bunu kullanır (tetik sözcüğü {character.lora_trigger || `vschar${character.id}`}). Farklı açılardan
        4-10 görsel en iyisidir. Sonuç uygulama açıkken iner.
        {character.lora_cost_tl > 0 && ` Bu karakter için harcanan: ${character.lora_cost_tl.toFixed(2)} TL.`}
      </p>
    </Card>
  );
}

const EMPTY: Form = { name: "", personality: "", description: "", creation_method: "foto" };

export default function CharacterForm() {
  const router = useRouter();
  const id = useSearchParams().get("id");
  const [form, setForm] = useState<Form>(EMPTY);
  const [saved, setSaved] = useState<Character | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [candidateStyle, setCandidateStyle] = useState("3d");
  const [saveState, setSaveState] = useState<"" | "saving" | "saved">("");

  useEffect(() => {
    if (saveState !== "saved") return;
    const timer = setTimeout(() => setSaveState(""), 2500);
    return () => clearTimeout(timer);
  }, [saveState]);

  useEffect(() => {
    if (!id) return;
    void api.get<Character>(`/api/characters/${id}`).then((c) => {
      setSaved(c);
      setForm({ name: c.name, personality: c.personality, description: c.description, creation_method: c.creation_method });
    });
  }, [id]);

  const run = async (action: () => Promise<Character>) => {
    try {
      setError(null);
      const c = await action();
      setSaved(c);
      return c;
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  };

  const save = async () => {
    setSaveState("saving");
    const c = await run(() =>
      saved ? api.put<Character>(`/api/characters/${saved.id}`, form) : api.post<Character>("/api/characters", form),
    );
    setSaveState(c ? "saved" : "");
    if (c && !saved) router.replace(`/characters/edit/?id=${c.id}`);
  };

  const remove = async () => {
    if (!saved || !confirm(`"${saved.name}" silinsin mi?`)) return;
    try {
      await api.del(`/api/characters/${saved.id}`);
      router.push("/characters/");
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  };

  const pending = Boolean(saved?.candidates.some((k) => k.status === "bekliyor" || k.status === "uretiliyor"));
  const training = saved?.lora_status === "egitiliyor";
  useEffect(() => {
    if (!(pending || training) || !saved) return;
    const timer = setInterval(() => {
      void api.get<Character>(`/api/characters/${saved.id}`).then(setSaved);
    }, pending ? 2000 : 4000);
    return () => clearInterval(timer);
  }, [pending, training, saved?.id]); // eslint-disable-line react-hooks/exhaustive-deps

  const generateCandidates = async () => {
    if (!saved) return;
    const dirty = (Object.keys(form) as (keyof Form)[]).some((k) => form[k] !== saved[k]);
    if (dirty && !(await run(() => api.put<Character>(`/api/characters/${saved.id}`, form)))) return;
    await run(() => api.post<Character>(`/api/characters/${saved.id}/candidates`, { style: candidateStyle, count: 4 }));
  };

  const missing = new Set(saved?.missing ?? []);
  const set = <K extends keyof Form>(key: K, value: Form[K]) => setForm((f) => ({ ...f, [key]: value }));

  return (
    <>
      <PageHeader title={saved ? `Karakter: ${saved.name || "(adsız)"}` : "Yeni karakter"}>
        <Button variant="ghost" onClick={() => router.push("/characters/")}>
          Listeye dön
        </Button>
        {saved && (
          <Button variant="danger" onClick={remove}>
            Sil
          </Button>
        )}
        <Button onClick={save} disabled={saveState === "saving"}>
          {saveState === "saving" ? "Kaydediliyor..." : saveState === "saved" ? "Kaydedildi ✓" : "Kaydet"}
        </Button>
      </PageHeader>
      <ErrorText error={error} />

      <div className="mt-2 grid grid-cols-2 gap-6">
        <Card className="flex flex-col gap-4">
          <Field label="İsim">
            <input className="input" value={form.name} onChange={(e) => set("name", e.target.value)} />
          </Field>
          <Field label="Oluşturma yolu">
            <select
              className="input"
              value={form.creation_method}
              onChange={(e) => set("creation_method", e.target.value as Form["creation_method"])}
            >
              <option value="foto">Gerçek fotoğraf (kendim veya izin veren biri)</option>
              <option value="tarif">Tariften üretim (aday görsellerden seç)</option>
            </select>
          </Field>
          <Field
            label="Sabit tarif"
            error={missing.has("sabit tarif")}
            hint="Yüz, saç, yaş, kıyafet, ayırt edici özellikler. Her sahne prompt'una eklenir."
          >
            <textarea
              rows={5}
              className={`input ${saved && missing.has("sabit tarif") ? "input-error" : ""}`}
              value={form.description}
              onChange={(e) => set("description", e.target.value)}
            />
          </Field>
          <Field label="Kişilik" hint="Hikaye yazılırken kullanılır.">
            <textarea rows={3} className="input" value={form.personality} onChange={(e) => set("personality", e.target.value)} />
          </Field>
        </Card>

        <div className="flex flex-col gap-6">
          {form.creation_method === "tarif" && (
            <Card className="flex flex-col gap-3">
              <div className="text-sm text-slate-300">Tariften aday üret</div>
              <div className="flex flex-wrap items-center gap-2">
                <select
                  className="rounded-md border border-slate-700 bg-slate-900 px-3 py-2 text-sm text-slate-100 outline-none focus:border-indigo-400"
                  value={candidateStyle} onChange={(e) => setCandidateStyle(e.target.value)}>
                  <option value="3d">3D (Pixar tarzı)</option>
                  <option value="gercekci">Gerçekçi</option>
                  <option value="anime">Anime / 2D</option>
                </select>
                <Button onClick={generateCandidates} disabled={!saved || !form.description.trim() || pending}>
                  {pending ? "Üretiliyor..." : "4 aday üret"}
                </Button>
                {saved && saved.candidates.length > 0 && !pending && (
                  <Button variant="ghost" onClick={() => void run(() => api.del<Character>(`/api/characters/${saved.id}/candidates`))}>
                    Adayları temizle
                  </Button>
                )}
              </div>
              {!saved && <p className="text-xs text-slate-500">Önce kaydet.</p>}
              {saved && saved.candidates.length > 0 && (
                <div className="grid grid-cols-4 gap-2">
                  {saved.candidates.map((k) => (
                    <div key={k.id} className="flex flex-col gap-1">
                      <div
                        className="flex items-center justify-center overflow-hidden rounded-md bg-slate-800 text-xs text-slate-500"
                        style={{ aspectRatio: "896 / 1152" }}
                      >
                        {k.path ? (
                          // eslint-disable-next-line @next/next/no-img-element
                          <img src={fileUrl(k.path)} alt="" className="h-full w-full object-cover" />
                        ) : k.status === "hata" ? (
                          <span className="px-1 text-center text-rose-400" title={k.error}>
                            üretilemedi
                          </span>
                        ) : k.status === "uretiliyor" ? (
                          <span className="h-5 w-5 animate-spin rounded-full border-2 border-slate-600 border-t-indigo-400" />
                        ) : (
                          "sırada"
                        )}
                      </div>
                      {k.status === "hazir" && (
                        <button
                          className="rounded border border-slate-700 py-0.5 text-xs hover:bg-slate-800"
                          onClick={() => void run(() => api.post<Character>(`/api/characters/${saved.id}/candidates/${k.id}/choose`))}
                        >
                          Seç
                        </button>
                      )}
                    </div>
                  ))}
                </div>
              )}
              {saved?.candidates.find((k) => k.status === "hata") && (
                <p className="text-xs text-rose-400">{saved.candidates.find((k) => k.status === "hata")!.error}</p>
              )}
              <p className="text-xs text-slate-500">
                Sabit tarif İngilizce görünüş etiketine çevrilir ve her sahnede aynı kalır. Seçtiğin aday referans görsel olur; sahnelerde
                yüz benzerliği bunu kullanır. İlk üretimde motor açılır (1-2 dk).
              </p>
            </Card>
          )}
          <Card className="flex flex-col gap-3">
            <div className={`text-sm ${missing.has("referans görsel") ? "text-rose-400" : "text-slate-300"}`}>
              Referans görseller{missing.has("referans görsel") && " · eksik"}
            </div>
            {!saved && <p className="text-xs text-slate-500">Önce kaydet, sonra görsel yükle.</p>}
            <div className="grid grid-cols-3 gap-2">
              {saved?.images.map((img) => (
                <div key={img.id} className="group relative aspect-square overflow-hidden rounded-md bg-slate-800">
                  {/* eslint-disable-next-line @next/next/no-img-element */}
                  <img src={fileUrl(img.path)} alt="" className="h-full w-full object-cover" />
                  <button
                    className="absolute right-1 top-1 hidden rounded bg-black/70 px-2 text-xs text-rose-300 group-hover:block"
                    onClick={() => void run(() => api.del<Character>(`/api/characters/${saved.id}/images/${img.id}`))}
                  >
                    sil
                  </button>
                </div>
              ))}
            </div>
            <input
              type="file"
              accept="image/png,image/jpeg,image/webp"
              multiple
              disabled={!saved}
              className="text-sm"
              onChange={async (e) => {
                const files = Array.from(e.target.files ?? []);
                e.target.value = "";
                for (const file of files) {
                  await run(() => api.upload<Character>(`/api/characters/${saved!.id}/images`, file));
                }
              }}
            />
            <p className="text-xs text-slate-500">Birden fazla açı önerilir.</p>
          </Card>

          <Card className="flex flex-col gap-3">
            <div className={`text-sm ${missing.has("ses") ? "text-rose-400" : "text-slate-300"}`}>
              Sabit ses{missing.has("ses") && " · eksik"}
            </div>
            {saved?.voice_path && <audio controls src={fileUrl(saved.voice_path)} className="w-full" />}
            <input
              type="file"
              accept="audio/*"
              disabled={!saved}
              className="text-sm"
              onChange={(e) => {
                const file = e.target.files?.[0];
                e.target.value = "";
                if (file) void run(() => api.upload<Character>(`/api/characters/${saved!.id}/voice`, file));
              }}
            />
            <p className="text-xs text-slate-500">
              5-10 saniyelik, arka planı sessiz, tek kişilik kayıt. Bu sesten Türkçe ve İngilizce klonlanır.
            </p>
            {saved?.voice_path && <VoicePreview characterId={saved.id} />}
          </Card>

          {saved && <LoraCard character={saved} run={run} />}
        </div>
      </div>
    </>
  );
}
