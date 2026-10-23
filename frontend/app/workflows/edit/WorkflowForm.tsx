"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useState } from "react";
import { Button, Card, ErrorText, Field, MissingList, PageHeader } from "@/components/ui";
import { api, formatMinutes, getOptions } from "@/lib/api";
import { desktop, useHasDesktop } from "@/lib/desktop";
import type { Character, Option, Options, SettingsView, Workflow } from "@/lib/types";

type Form = Omit<
  Workflow,
  "id" | "character_names" | "missing" | "est_minutes" | "est_image_minutes" | "video_count" | "narrator_voice_path"
>;

const EMPTY: Form = {
  name: "",
  platform: null,
  duration_sec: null,
  language: null,
  style: null,
  custom_style: "",
  content_type: null,
  narrator_mode: null,
  narrator_character_id: null,
  subtitle_style: null,
  general_prompt: "",
  scene_mode: "karma",
  english_level: "A2",
  output_dir: "",
  character_ids: [],
};

const toForm = (wf: Workflow): Form =>
  Object.fromEntries(Object.keys(EMPTY).map((k) => [k, wf[k as keyof Form]])) as Form;

function Select<T extends string | number>({
  value,
  options,
  onChange,
  error,
}: {
  value: T | null;
  options: Option<T>[];
  onChange: (v: T | null) => void;
  error?: boolean;
}) {
  return (
    <select
      className={`input ${error ? "input-error" : ""}`}
      value={value ?? ""}
      onChange={(e) => {
        const raw = e.target.value;
        if (!raw) return onChange(null);
        const match = options.find((o) => String(o.value) === raw);
        onChange(match ? match.value : null);
      }}
    >
      <option value="">Seç...</option>
      {options.map((o) => (
        <option key={String(o.value)} value={String(o.value)}>
          {o.label}
        </option>
      ))}
    </select>
  );
}

export default function WorkflowForm({ home = false }: { home?: boolean }) {
  const router = useRouter();
  const params = useSearchParams();
  const id = home ? null : params.get("id");

  const [options, setOptions] = useState<Options | null>(null);
  const [characters, setCharacters] = useState<Character[]>([]);
  const [form, setForm] = useState<Form>(EMPTY);
  const [saved, setSaved] = useState<Workflow | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [justSaved, setJustSaved] = useState(false);
  const hasDesktop = useHasDesktop();

  useEffect(() => {
    if (!justSaved) return;
    const timer = setTimeout(() => setJustSaved(false), 2500);
    return () => clearTimeout(timer);
  }, [justSaved]);

  useEffect(() => {
    void getOptions().then(setOptions);
    void api.get<Character[]>("/api/characters").then(setCharacters);
  }, []);

  useEffect(() => {
    if (!id) {
      void api.get<SettingsView>("/api/settings").then((s) =>
        setForm((f) => ({ ...f, output_dir: f.output_dir || s.values.default_output_dir })),
      );
      return;
    }
    void api.get<Workflow>(`/api/workflows/${id}`).then((wf) => {
      setSaved(wf);
      setForm(toForm(wf));
    });
  }, [id]);

  const missingFields = new Set(saved?.missing.map((m) => m.field) ?? []);
  const bad = (field: string) => missingFields.has(field);
  const set = <K extends keyof Form>(key: K, value: Form[K]) => setForm((f) => ({ ...f, [key]: value }));

  const save = async () => {
    setSaving(true);
    setError(null);
    try {
      const wf = saved
        ? await api.put<Workflow>(`/api/workflows/${saved.id}`, form)
        : await api.post<Workflow>("/api/workflows", form);
      setSaved(wf);
      setJustSaved(true);
      if (!saved) router.replace(`/workflows/edit/?id=${wf.id}`);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setSaving(false);
    }
  };

  const uploadNarrator = async (file: File | undefined) => {
    if (!file || !saved) return;
    try {
      setSaved(await api.upload<Workflow>(`/api/workflows/${saved.id}/narrator-voice`, file));
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  };

  const pickFolder = async () => {
    const folder = await desktop()?.pickFolder();
    if (folder) set("output_dir", folder);
  };

  const toggleCharacter = (cid: number) =>
    set(
      "character_ids",
      form.character_ids.includes(cid) ? form.character_ids.filter((x) => x !== cid) : [...form.character_ids, cid],
    );

  if (!options) return <p className="text-sm text-slate-400">Yükleniyor...</p>;
  const platform = options.platforms.find((p) => p.value === form.platform);
  const selectedCharacters = characters.filter((c) => form.character_ids.includes(c.id));

  return (
    <>
      <PageHeader title={saved ? `Workflow: ${saved.name || "(adsız)"}` : "Yeni workflow"}>
        {!home && (
          <Button variant="ghost" onClick={() => router.push("/")}>
            Listeye dön
          </Button>
        )}
        <Button onClick={save} disabled={saving}>
          {saving ? "Kaydediliyor..." : justSaved ? "Kaydedildi ✓" : "Kaydet"}
        </Button>
      </PageHeader>

      <div className="grid grid-cols-1 gap-6 xl:grid-cols-[1fr_320px]">
        <div className="flex flex-col gap-6">
          <Card className="grid grid-cols-2 gap-4">
            <div className="col-span-2">
              <Field label="Workflow adı" error={bad("name")}>
                <input
                  className={`input ${bad("name") ? "input-error" : ""}`}
                  value={form.name}
                  onChange={(e) => set("name", e.target.value)}
                  placeholder="Örn. İngilizce çocuk masalları"
                />
              </Field>
            </div>
            <Field
              label="Platform ve format"
              error={bad("platform")}
              hint={platform ? `${platform.aspect} · ${platform.resolution}` : undefined}
            >
              <Select value={form.platform} options={options.platforms} onChange={(v) => set("platform", v)} error={bad("platform")} />
            </Field>
            <Field label="Süre" error={bad("duration_sec")}>
              <Select value={form.duration_sec} options={options.durations} onChange={(v) => set("duration_sec", v)} error={bad("duration_sec")} />
            </Field>
            <Field label="Dil" error={bad("language")} hint="Hikaye, ses, altyazı ve kapak bu dilde olur.">
              <Select value={form.language} options={options.languages} onChange={(v) => set("language", v)} error={bad("language")} />
            </Field>
            <Field label="Görsel tarz" error={bad("style")}>
              <Select value={form.style} options={options.styles} onChange={(v) => set("style", v)} error={bad("style")} />
            </Field>
            {form.style === "ozel" && (
              <div className="col-span-2">
                <Field label="Özel tarz tarifi" error={bad("custom_style")}>
                  <input
                    className={`input ${bad("custom_style") ? "input-error" : ""}`}
                    value={form.custom_style}
                    onChange={(e) => set("custom_style", e.target.value)}
                  />
                </Field>
              </div>
            )}
            <Field label="İçerik türü" error={bad("content_type")}>
              <Select value={form.content_type} options={options.content_types} onChange={(v) => set("content_type", v)} error={bad("content_type")} />
            </Field>
            {form.content_type === "ingilizce" && (
              <Field label="İngilizce seviyesi" error={bad("english_level")} hint="Cümle uzunluğu, kelimeler ve konuşma hızı buna göre ayarlanır.">
                <Select value={form.english_level} options={options.english_levels} onChange={(v) => set("english_level", v ?? "A2")} />
              </Field>
            )}
            <Field label="Altyazı stili" error={bad("subtitle_style")}>
              <Select value={form.subtitle_style} options={options.subtitle_styles} onChange={(v) => set("subtitle_style", v)} error={bad("subtitle_style")} />
            </Field>
            <Field label="Sahne modu" error={bad("scene_mode")}>
              <Select value={form.scene_mode} options={options.scene_modes} onChange={(v) => set("scene_mode", v ?? "karma")} />
            </Field>
            <Field label="Anlatıcı" error={bad("narrator_mode")}>
              <Select value={form.narrator_mode} options={options.narrator_modes} onChange={(v) => set("narrator_mode", v)} error={bad("narrator_mode")} />
            </Field>
            {form.narrator_mode === "karakter" && (
              <div className="col-span-2">
                <Field label="Anlatıcı karakter" error={bad("narrator_character_id")} hint="Aşağıda seçili karakterlerden biri.">
                  <Select
                    value={form.narrator_character_id}
                    options={selectedCharacters.map((c) => ({ value: c.id, label: c.name }))}
                    onChange={(v) => set("narrator_character_id", v)}
                    error={bad("narrator_character_id")}
                  />
                </Field>
              </div>
            )}
            {form.narrator_mode === "ayri" && (
              <div className="col-span-2">
                <Field
                  label="Anlatıcı ses örneği"
                  error={bad("narrator_voice_path")}
                  hint={
                    !saved
                      ? "Önce kaydet, sonra ses dosyası yükle."
                      : saved.narrator_voice_path
                        ? "Yüklü. Yeni dosya seçersen değişir."
                        : "Birkaç saniyelik temiz bir kayıt (.wav, .mp3)."
                  }
                >
                  <input
                    type="file"
                    accept="audio/*"
                    disabled={!saved}
                    className="text-sm"
                    onChange={(e) => void uploadNarrator(e.target.files?.[0])}
                  />
                </Field>
              </div>
            )}
          </Card>

          <Card>
            <Field label="Genel prompt" error={bad("general_prompt")} hint="Kanal konsepti, ton, hedef kitle, kaçınılacak şeyler.">
              <textarea
                rows={6}
                className={`input ${bad("general_prompt") ? "input-error" : ""}`}
                value={form.general_prompt}
                onChange={(e) => set("general_prompt", e.target.value)}
              />
            </Field>
          </Card>

          <Card>
            <div className={`mb-3 text-sm ${bad("characters") ? "text-rose-400" : "text-slate-300"}`}>
              Karakterler{bad("characters") && " · en az bir tam karakter gerekli"}
            </div>
            {characters.length === 0 && (
              <p className="text-sm text-slate-400">Karakter Kütüphanesi boş. Önce orada bir karakter oluştur.</p>
            )}
            <div className="grid grid-cols-2 gap-2">
              {characters.map((c) => (
                <label
                  key={c.id}
                  className="flex cursor-pointer items-center gap-3 rounded-md border border-slate-800 px-3 py-2 hover:bg-slate-800/50"
                >
                  <input type="checkbox" checked={form.character_ids.includes(c.id)} onChange={() => toggleCharacter(c.id)} />
                  <span className="text-sm">{c.name || "(adsız)"}</span>
                  {c.missing.length > 0 && (
                    <span className="ml-auto text-xs text-rose-400">eksik: {c.missing.join(", ")}</span>
                  )}
                </label>
              ))}
            </div>
          </Card>

          <Card>
            <Field label="Çıktı klasörü" error={bad("output_dir")}>
              <div className="flex gap-2">
                <input
                  className={`input ${bad("output_dir") ? "input-error" : ""}`}
                  value={form.output_dir}
                  onChange={(e) => set("output_dir", e.target.value)}
                  placeholder="C:\Users\...\Videolar"
                />
                {hasDesktop && (
                  <Button type="button" variant="ghost" onClick={pickFolder}>
                    Seç
                  </Button>
                )}
              </div>
            </Field>
          </Card>
        </div>

        <div className="order-first flex flex-col gap-4 xl:order-none">
          <ErrorText error={error} />
          {saved ? (
            <MissingList missing={saved.missing} />
          ) : (
            <Card className="text-sm text-slate-400">Kaydedince eksik alanlar burada listelenir.</Card>
          )}
          {saved && (
            <Card className="text-sm text-slate-300">
              <div className="text-xs text-slate-500">Laptop tahmini (video başına)</div>
              <div className="mt-1 text-lg">{formatMinutes(saved.est_minutes)}</div>
              {saved.est_image_minutes > 0 && (
                <div className="text-xs text-slate-500">
                  + görseller {formatMinutes(saved.est_image_minutes)} (storyboard, üretimden önce) · toplam{" "}
                  {formatMinutes(saved.est_minutes + saved.est_image_minutes)}
                </div>
              )}
              <p className="mt-2 text-xs text-slate-500">Bu laptopta ölçülen sürelerden hesaplanır.</p>
            </Card>
          )}
          {saved && (
            <Button disabled={saved.missing.length > 0} onClick={() => router.push(`/videos/new/?workflow=${saved.id}`)}>
              Yeni video
            </Button>
          )}
        </div>
      </div>
    </>
  );
}
