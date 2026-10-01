"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useState } from "react";
import { Button, Card, ErrorText, Field, PageHeader } from "@/components/ui";
import { api, fileUrl } from "@/lib/api";
import type { Character } from "@/lib/types";

type Form = Pick<Character, "name" | "personality" | "description" | "creation_method">;
const EMPTY: Form = { name: "", personality: "", description: "", creation_method: "foto" };

export default function CharacterForm() {
  const router = useRouter();
  const id = useSearchParams().get("id");
  const [form, setForm] = useState<Form>(EMPTY);
  const [saved, setSaved] = useState<Character | null>(null);
  const [error, setError] = useState<string | null>(null);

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
    const c = await run(() =>
      saved ? api.put<Character>(`/api/characters/${saved.id}`, form) : api.post<Character>("/api/characters", form),
    );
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
        <Button onClick={save}>Kaydet</Button>
      </PageHeader>
      <ErrorText error={error} />

      <div className="mt-2 grid grid-cols-2 gap-6">
        <Card className="flex flex-col gap-4">
          <Field label="İsim">
            <input className="input" value={form.name} onChange={(e) => set("name", e.target.value)} />
          </Field>
          <Field label="Oluşturma yolu" hint="Tariften aday üretme Faz 3'te ComfyUI ile gelir.">
            <select
              className="input"
              value={form.creation_method}
              onChange={(e) => set("creation_method", e.target.value as Form["creation_method"])}
            >
              <option value="foto">Gerçek fotoğraf (kendim veya izin veren biri)</option>
              <option value="tarif">Tariften üretim (Faz 3)</option>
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
          <p className="text-xs text-slate-500">LoRA isteğe bağlıdır; bulutta bir kere, ücretli eğitilir (Faz 7).</p>
        </Card>

        <div className="flex flex-col gap-6">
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
            <p className="text-xs text-slate-500">Birkaç saniyelik temiz kayıt. Klonlama Faz 4&apos;te.</p>
          </Card>
        </div>
      </div>
    </>
  );
}
