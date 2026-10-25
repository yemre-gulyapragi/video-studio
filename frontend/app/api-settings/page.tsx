"use client";

import { useState } from "react";
import SettingsForm, { SecretInput } from "@/components/SettingsForm";
import { Button, Card, ErrorText, Field, PageHeader } from "@/components/ui";
import { api } from "@/lib/api";
import type { EngineStatus, VoiceStatus } from "@/lib/types";
import { useLoad } from "@/lib/useLoad";

// videostudio.md bölüm 8 ile aynı. Lisanslar kurulumdan önce yeniden doğrulanır.
const MODELS = [
  { job: "Hikaye ve senaryo", model: "Gemini API (ücretsiz kota)", license: "Açık kaynak değil · bilinen istisna", phase: 2 },
  { job: "Görsel motoru", model: "ComfyUI (taşınabilir, yerel)", license: "GPL-3.0 · ayrı program", phase: 3 },
  { job: "Karakter tutarlı görsel", model: "SDXL base 1.0 + isteğe bağlı LoRA", license: "CreativeML OpenRAIL++-M", phase: 3 },
  { job: "Hızlı görsel (8 adım)", model: "SDXL-Lightning LoRA", license: "CreativeML OpenRAIL++-M", phase: 3 },
  { job: "Yüz / karakter benzerliği", model: "IP-Adapter Plus SDXL + CLIP ViT-H", license: "Apache 2.0 · MIT", phase: 3 },
  { job: "Seslendirme ve ses klonlama", model: "Chatterbox Multilingual 0.1.7", license: "MIT (1 Ekim 2026 doğrulandı)", phase: 4 },
  { job: "Altyazı zamanlaması", model: "faster-whisper + Whisper large-v3-turbo", license: "MIT · MIT", phase: 4 },
  {
    job: "Görselden video",
    model: "LTX-Video 2B 0.9.8 distilled (fp8) + T5-XXL fp8",
    license: "LTXV Open Weights 0.X: yıllık geliri 10 M$ altına ticari serbest, yapay zeka beyanı zorunlu · Apache 2.0",
    phase: 5,
  },
  {
    job: "Dudak senkronu (gerçekçi)",
    model: "MuseTalk 1.5 + sd-vae-ft-mse + whisper-tiny",
    license: "MIT · MIT · Apache 2.0 (LatentSync InsightFace istediği için seçilmedi)",
    phase: 5,
  },
  { job: "Yüz bulma ve takip", model: "YuNet (OpenCV Zoo)", license: "MIT", phase: 5 },
  { job: "Ağız hareketi (anime / 3D)", model: "Kendi kodumuz (sese göre çene açma)", license: "Lisans gerekmez", phase: 5 },
  { job: "Birleştirme, kamera hareketi", model: "FFmpeg", license: "LGPL / GPL · ayrı program", phase: 4 },
  {
    job: "Bulut işçi (elle gönderim)",
    model: "RunPod Serverless (uç noktadaki model)",
    license: "Uç noktadaki modele göre; paket yereldeki onaylı iş",
    phase: 6,
  },
];

function Check({ ok, label }: { ok: boolean | null; label: string }) {
  return (
    <span className={ok ? "text-emerald-300" : ok === null ? "text-slate-500" : "text-rose-300"}>
      {ok ? "✓" : ok === null ? "·" : "✗"} {label}
    </span>
  );
}

function EngineCard() {
  const { data: engine, setData, reload } = useLoad<EngineStatus>("/api/engine", 5000);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const call = async (path: string) => {
    setBusy(true);
    setError(null);
    try {
      setData(await api.post<EngineStatus>(path));
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
      await reload();
    } finally {
      setBusy(false);
    }
  };

  return (
    <Card className="mb-6 flex flex-col gap-3">
      <div className="flex items-center justify-between gap-4">
        <div className="text-sm font-medium">Görsel motoru (ComfyUI)</div>
        {engine && (
          <div className="flex gap-2">
            {!engine.running && (
              <Button variant="ghost" disabled={busy || !engine.installed} onClick={() => call("/api/engine/start")}>
                {busy ? "Açılıyor..." : "Şimdi aç"}
              </Button>
            )}
            {engine.running && engine.started_here && (
              <Button variant="ghost" disabled={busy} onClick={() => call("/api/engine/stop")}>
                Kapat (VRAM boşalt)
              </Button>
            )}
          </div>
        )}
      </div>
      {!engine ? (
        <p className="text-sm text-slate-400">Kontrol ediliyor...</p>
      ) : (
        <>
          <div className="flex flex-wrap gap-x-5 gap-y-1 text-sm">
            <Check ok={engine.installed} label="ComfyUI kurulu" />
            <Check ok={engine.models.sdxl} label="SDXL" />
            <Check ok={engine.models.lightning} label="Lightning" />
            <Check ok={engine.models.ipadapter} label="IP-Adapter" />
            <Check ok={engine.models.ltxv} label="LTX-Video" />
            <Check ok={engine.models.wan} label="Wan 2.2" />
            <Check ok={engine.models.wan_hizli} label="Wan hızlı animasyon" />
            <Check ok={engine.models.ltx23} label="LTX-2.3 (dudak senkronlu)" />
            <Check ok={engine.models.flux} label="FLUX Kontext" />
            <Check ok={engine.running} label={engine.running ? "çalışıyor" : "kapalı (ilk işte açılır)"} />
            {engine.running && <Check ok={engine.ipadapter_node} label="IP-Adapter düğümü" />}
          </div>
          {(!engine.installed || !engine.models.ltxv || !engine.models.wan) && (
            <p className="text-xs text-slate-500">
              Kurulum: proje klasöründe <code>.venv\Scripts\python.exe scripts\comfyui_kur.py</code> (yaklaşık 35 GB indirir, kaldığı yerden
              devam eder). Seçili video modeli yoksa yalnızca &quot;kamera&quot; sahneleri üretilebilir.
            </p>
          )}
        </>
      )}
      <ErrorText error={error} />
    </Card>
  );
}

function VoiceCard() {
  const { data: v } = useLoad<VoiceStatus>("/api/engine/voice", 10000);
  return (
    <Card className="mb-6 flex flex-col gap-3">
      <div className="text-sm font-medium">Ses ve dudak motoru (Chatterbox, faster-whisper, MuseTalk) ve FFmpeg</div>
      {!v ? (
        <p className="text-sm text-slate-400">Kontrol ediliyor...</p>
      ) : (
        <>
          <div className="flex flex-wrap gap-x-5 gap-y-1 text-sm">
            <Check ok={v.installed} label="Ses ortamı kurulu" />
            <Check ok={v.models.tts} label="Chatterbox Multilingual" />
            <Check ok={v.models.whisper} label="Whisper large-v3-turbo" />
            <Check
              ok={v.models.musetalk && v.models.musetalk_vae && v.models.musetalk_audio}
              label="MuseTalk 1.5"
            />
            <Check ok={v.models.face} label="YuNet yüz bulucu" />
            <Check ok={v.ffmpeg} label="FFmpeg" />
          </div>
          <p className="text-xs text-slate-500">
            {v.installed && Object.values(v.models).every(Boolean) && v.ffmpeg
              ? "Üretimde her aşama için açılır, iş bitince kapanır; ekran kartı belleğini ComfyUI ile sırayla kullanır."
              : "Kurulum: proje klasöründe .venv\\Scripts\\python.exe scripts\\ses_kur.py (yaklaşık 12 GB, kaldığı yerden devam eder)."}
          </p>
        </>
      )}
    </Card>
  );
}

export default function ApiSettingsPage() {
  const [telegramNote, setTelegramNote] = useState<string | null>(null);
  return (
    <>
      <PageHeader title="API / Motor Ayarları" />
      <EngineCard />
      <VoiceCard />
      <SettingsForm>
        {(s) => (
          <>
            <Card className="flex flex-col gap-4">
              <Field label="Gemini API anahtarı" hint="Görsel / video istemleri, müzik ve hikaye için. Yalnızca bu bilgisayarda saklanır.">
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
              <div className="grid grid-cols-2 gap-4">
                <Field label="Yapay zeka sağlayıcısı" hint="OmniRoute: önce yerel yönlendirici denenir, kapalıysa doğrudan Gemini.">
                  <select className="input" value={s.values.llm_provider ?? "omniroute"} onChange={(e) => s.set("llm_provider", e.target.value)}>
                    <option value="omniroute">OmniRoute + Gemini yedek</option>
                    <option value="gemini">Yalnız Gemini</option>
                  </select>
                </Field>
                <Field label="OmniRoute adresi" hint="Panel: http://localhost:20128">
                  <input className="input" value={s.values.omniroute_url ?? ""} onChange={(e) => s.set("omniroute_url", e.target.value)} />
                </Field>
              </div>
              <Field label="OmniRoute modelleri" hint="Virgülle, sırayla denenir. Ör. gemini/gemini-flash-lite-latest, groq/llama-3.3-70b-versatile">
                <input className="input" value={s.values.omniroute_models ?? ""} onChange={(e) => s.set("omniroute_models", e.target.value)} />
              </Field>
              <Field label="OmniRoute API anahtarı" hint="Yerelde gerekmez; OmniRoute'ta anahtar zorunlu yapılırsa buraya.">
                <SecretInput s={s} name="omniroute_api_key" placeholder="İsteğe bağlı" />
              </Field>
              <Field label="ComfyUI adresi" hint="Yerel görsel ve video motoru. Uygulama gerektiğinde kendisi açar.">
                <input className="input" value={s.values.comfyui_url ?? ""} onChange={(e) => s.set("comfyui_url", e.target.value)} />
              </Field>
              <div className="grid grid-cols-2 gap-4">
                <Field label="Görsel modeli" hint="FLUX: karakterler referans görsele çok benzer, görsel başı ~1 dk. SDXL: hızlı, karakterler karışabilir.">
                  <select className="input" value={s.values.image_model ?? "flux"} onChange={(e) => s.set("image_model", e.target.value)}>
                    <option value="flux">FLUX.1 Kontext (kaliteli)</option>
                    <option value="sdxl">SDXL + IP-Adapter (hızlı)</option>
                  </select>
                </Field>
                <Field label="Kanal rengi" hint="Kutu altyazı, seviye rozeti ve kapak görselinde kullanılır.">
                  <input
                    className="input h-10 p-1"
                    type="color"
                    value={s.values.brand_color || "#7B1FE8"}
                    onChange={(e) => s.set("brand_color", e.target.value)}
                  />
                </Field>
              </div>
              <Field label="Hızlı kesme (saniye)" hint="Çekim çekim modunda her klip bu aralıkla geniş / yakın / orta plana kesilir. 0: kapalı.">
                <input
                  className="input"
                  type="number"
                  min="0"
                  step="0.1"
                  value={s.values.fast_cut_seconds ?? "1.8"}
                  onChange={(e) => s.set("fast_cut_seconds", e.target.value)}
                />
              </Field>
              <div className="grid grid-cols-2 gap-4">
                <Field label="Görsel kalitesi" hint="Hızlı: 8 adım, laptopta görsel başı ~10-20 sn. Kaliteli: 28 adım, ~1 dk.">
                  <select className="input" value={s.values.image_quality ?? "hizli"} onChange={(e) => s.set("image_quality", e.target.value)}>
                    <option value="hizli">Hızlı (SDXL-Lightning)</option>
                    <option value="kaliteli">Kaliteli (SDXL 28 adım)</option>
                  </select>
                </Field>
                <Field label="Video modeli" hint="LTX-2.3: karakter repliğin sesine göre konuşur (ağız sese oturur); 5 sn'lik çekim ~6-7 dk, üretim sırasında ComfyUI kapanır. Wan hızlı: ~5 dk, ağız sese uymaz. Wan kaliteli: ~20 dk. LTX-Video 2B: hızlı ama kısıtlı hareket.">
                  <select className="input" value={s.values.video_model ?? "ltx23"} onChange={(e) => s.set("video_model", e.target.value)}>
                    <option value="ltx23">LTX-2.3 konuşan animasyon, dudak senkronlu (önerilen)</option>
                    <option value="wan_hizli">Wan 2.2 5B hızlı animasyon</option>
                    <option value="wan">Wan 2.2 5B (kaliteli, çok yavaş)</option>
                    <option value="ltx">LTX-Video 2B (hızlı)</option>
                  </select>
                </Field>
              </div>
              <div className="grid grid-cols-2 gap-4">
                <Field label="Karakter benzerliği gücü" hint="0.3 serbest · 0.5 dengeli · 0.8 referansa çok yakın (poz kısıtlanır).">
                  <input
                    className="input"
                    type="number"
                    min={0}
                    max={1}
                    step={0.05}
                    value={s.values.ipadapter_weight ?? "0.5"}
                    onChange={(e) => s.set("ipadapter_weight", e.target.value)}
                  />
                </Field>
              </div>
              <div className="grid grid-cols-2 gap-4">
                <Field label="Ses duygu yoğunluğu" hint="0.3 düz · 0.5 doğal · 0.8 abartılı. Sahne duygusuna göre ±0.15 oynar.">
                  <input
                    className="input"
                    type="number"
                    min={0.25}
                    max={1}
                    step={0.05}
                    value={s.values.voice_exaggeration ?? "0.5"}
                    onChange={(e) => s.set("voice_exaggeration", e.target.value)}
                  />
                </Field>
                <Field label="Müzik seviyesi" hint="Konuşma yokken müziğin gücü (0-1). Konuşma sırasında ayrıca kısılır.">
                  <input
                    className="input"
                    type="number"
                    min={0}
                    max={1}
                    step={0.05}
                    value={s.values.music_volume ?? "0.25"}
                    onChange={(e) => s.set("music_volume", e.target.value)}
                  />
                </Field>
              </div>
              <Field label="RunPod API anahtarı" hint="Yalnızca elle 'Buluta gönder' dediğin işlerde kullanılır.">
                <SecretInput s={s} name="runpod_api_key" />
              </Field>
              <Field label="RunPod endpoint kimliği" hint="Serverless endpoint. İmaj, paketi alıp final.mp4 döndürür.">
                <input
                  className="input"
                  value={s.values.runpod_endpoint_id ?? ""}
                  onChange={(e) => s.set("runpod_endpoint_id", e.target.value)}
                />
              </Field>
              <div className="grid grid-cols-3 gap-4">
                <Field label="Saatlik ücret (USD)" hint="Tahmin ve fatura. RunPod fiyatı değişince güncelle.">
                  <input
                    className="input"
                    type="number"
                    min={0}
                    step={0.01}
                    value={s.values.runpod_hourly_usd ?? ""}
                    onChange={(e) => s.set("runpod_hourly_usd", e.target.value)}
                  />
                </Field>
                <Field label="Dolar kuru (TL)" hint="Çalışma süresi bu kurla TL'ye çevrilir.">
                  <input
                    className="input"
                    type="number"
                    min={0}
                    step={0.1}
                    value={s.values.usd_try ?? ""}
                    onChange={(e) => s.set("usd_try", e.target.value)}
                  />
                </Field>
                <Field label="Aylık uyarı (TL)" hint="Aşınca dashboard uyarır. Gönderim durmaz. 0 kapatır.">
                  <input
                    className="input"
                    type="number"
                    min={0}
                    step={1}
                    value={s.values.cloud_warn_tl ?? ""}
                    onChange={(e) => s.set("cloud_warn_tl", e.target.value)}
                  />
                </Field>
              </div>
              <Field label="Telegram bot anahtarı" hint="Yalnızca hikaye onayı, yalnızca laptop açıkken.">
                <SecretInput s={s} name="telegram_bot_token" />
              </Field>
              <Field label="Telegram sohbet kimliği" hint="Önce anahtarı kaydet. Bota /start yaz, sonra kimliği bul.">
                <div className="flex gap-2">
                  <input className="input" value={s.values.telegram_chat_id ?? ""} onChange={(e) => s.set("telegram_chat_id", e.target.value)} />
                  <Button
                    type="button"
                    variant="ghost"
                    onClick={async () => {
                      try {
                        setTelegramNote(null);
                        const found = await api.post<{ chats: { id: string; name: string }[] }>("/api/settings/telegram/discover");
                        if (!found.chats.length) {
                          setTelegramNote("Bot henüz mesaj almamış. Telegram'da bota /start yazıp tekrar dene.");
                          return;
                        }
                        s.set("telegram_chat_id", found.chats[0].id);
                        setTelegramNote(found.chats.map((c) => `${c.name || "sohbet"}: ${c.id}`).join(" · ") + " — kaydetmeyi unutma.");
                      } catch (e) {
                        setTelegramNote(e instanceof Error ? e.message : String(e));
                      }
                    }}
                  >
                    Kimliği bul
                  </Button>
                </div>
                {telegramNote && <p className="mt-1 text-xs text-slate-400">{telegramNote}</p>}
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
