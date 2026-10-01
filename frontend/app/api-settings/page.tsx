"use client";

import SettingsForm, { SecretInput } from "@/components/SettingsForm";
import { Card, Field, PageHeader } from "@/components/ui";

// videostudio.md bölüm 8 ile aynı. Lisanslar kurulumdan önce yeniden doğrulanır.
const MODELS = [
  { job: "Hikaye ve senaryo", model: "Gemini API (ücretsiz kota)", license: "Açık kaynak değil · bilinen istisna", phase: 2 },
  { job: "Karakter tutarlı görsel", model: "SDXL + isteğe bağlı LoRA", license: "CreativeML OpenRAIL++-M", phase: 3 },
  { job: "Seslendirme", model: "Chatterbox Multilingual", license: "Kurulumda doğrulanacak", phase: 4 },
  { job: "Altyazı", model: "faster-whisper", license: "MIT", phase: 4 },
  { job: "Görselden video", model: "LTX-Video (FramePack yedek)", license: "Sürüme göre doğrulanacak", phase: 5 },
  { job: "Dudak senkronu (gerçekçi)", model: "LatentSync veya MuseTalk", license: "Kurulumda doğrulanacak", phase: 5 },
  { job: "Ağız hareketi (anime / 3D)", model: "Kendi kodumuz", license: "Lisans gerekmez", phase: 5 },
  { job: "Birleştirme, kamera hareketi", model: "FFmpeg", license: "LGPL / GPL", phase: 4 },
  { job: "Bulut video (elle gönderim)", model: "Wan (RunPod üzerinde)", license: "Apache 2.0", phase: 7 },
];

export default function ApiSettingsPage() {
  return (
    <>
      <PageHeader title="API / Motor Ayarları" />
      <SettingsForm>
        {(s) => (
          <>
            <Card className="flex flex-col gap-4">
              <Field label="Gemini API anahtarı" hint="Hikaye ve senaryo için. Yalnızca bu bilgisayarda saklanır.">
                <SecretInput s={s} name="gemini_api_key" placeholder="Google AI Studio anahtarı" />
              </Field>
              <div className="grid grid-cols-2 gap-4">
                <Field label="Gemini modeli" hint="Önce bu denenir.">
                  <input className="input" value={s.values.gemini_model ?? ""} onChange={(e) => s.set("gemini_model", e.target.value)} />
                </Field>
                <Field label="Yedek model" hint="Ana model yoğunsa veya kotası bittiyse.">
                  <input
                    className="input"
                    value={s.values.gemini_fallback_model ?? ""}
                    onChange={(e) => s.set("gemini_fallback_model", e.target.value)}
                  />
                </Field>
              </div>
              <Field label="ComfyUI adresi" hint="Yerel görsel ve video motoru (Faz 3).">
                <input className="input" value={s.values.comfyui_url ?? ""} onChange={(e) => s.set("comfyui_url", e.target.value)} />
              </Field>
              <Field label="RunPod API anahtarı" hint="Yalnızca elle 'Buluta gönder' dediğin işlerde kullanılır (Faz 7).">
                <SecretInput s={s} name="runpod_api_key" />
              </Field>
              <Field label="Telegram bot anahtarı" hint="Yalnızca hikaye onayı, yalnızca laptop açıkken (Faz 7).">
                <SecretInput s={s} name="telegram_bot_token" />
              </Field>
              <Field label="Telegram sohbet kimliği">
                <input className="input" value={s.values.telegram_chat_id ?? ""} onChange={(e) => s.set("telegram_chat_id", e.target.value)} />
              </Field>
            </Card>

            <Card className="p-0">
              <div className="px-5 pt-4 text-sm font-medium">Modeller ve lisansları</div>
              <p className="px-5 pb-3 text-xs text-slate-500">
                Kural: ticari kullanıma açık, ücretsiz, açık kaynak. XTTS v2, InstantID / InsightFace ve Wav2Lip kullanılmaz.
              </p>
              <table className="w-full text-sm">
                <thead className="text-left text-xs text-slate-500">
                  <tr className="border-t border-slate-800">
                    <th className="px-5 py-2 font-normal">İş</th>
                    <th className="py-2 font-normal">Model</th>
                    <th className="py-2 font-normal">Lisans</th>
                    <th className="px-5 py-2 font-normal">Faz</th>
                  </tr>
                </thead>
                <tbody>
                  {MODELS.map((m) => (
                    <tr key={m.job} className="border-t border-slate-800">
                      <td className="px-5 py-2 text-slate-300">{m.job}</td>
                      <td className="py-2">{m.model}</td>
                      <td className="py-2 text-slate-400">{m.license}</td>
                      <td className="px-5 py-2 text-slate-500">{m.phase}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </Card>
          </>
        )}
      </SettingsForm>
    </>
  );
}
