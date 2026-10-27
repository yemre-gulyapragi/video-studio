"use client";

import SettingsForm from "@/components/SettingsForm";
import { Button, Card, Field, PageHeader } from "@/components/ui";
import { desktop, useHasDesktop } from "@/lib/desktop";

function Toggle({ checked, onChange, label }: { checked: boolean; onChange: (v: boolean) => void; label: string }) {
  return (
    <label className="flex cursor-pointer items-center gap-3 text-sm">
      <input type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)} />
      {label}
    </label>
  );
}

export default function SettingsPage() {
  const hasDesktop = useHasDesktop();

  return (
    <>
      <PageHeader title="Ayarlar" />
      <SettingsForm>
        {(s) => (
          <>
            <Card>
              <Field label="Varsayılan çıktı klasörü" hint="Yeni workflow'larda otomatik dolar.">
                <div className="flex gap-2">
                  <input
                    className="input"
                    value={s.values.default_output_dir ?? ""}
                    onChange={(e) => s.set("default_output_dir", e.target.value)}
                  />
                  {hasDesktop && (
                    <Button
                      type="button"
                      variant="ghost"
                      onClick={async () => {
                        const folder = await desktop()?.pickFolder();
                        if (folder) s.set("default_output_dir", folder);
                      }}
                    >
                      Seç
                    </Button>
                  )}
                </div>
              </Field>
            </Card>

            <Card className="flex flex-col gap-4">
              <div>
                <div className="text-sm font-medium">Güç yönetimi</div>
                <p className="text-xs text-slate-500">
                  Üretim sürerken bilgisayar uyku moduna geçmez (buluttaki iş beklenirken de). Kapanmadan önce 60 saniyelik
                  geri sayım başlar; ekrandaki bantla iptal edebilirsin.
                </p>
              </div>
              <Toggle
                label="Arka plan modu (üretimi düşük öncelikte çalıştır, oyun açılınca duraklat)"
                checked={s.values.background_mode === "true"}
                onChange={(v) => s.set("background_mode", String(v))}
              />
              <Field
                label="Ağır programlar"
                hint="Arka plan modunda bunlardan biri açıkken üretim bekler, ekran kartı boşaltılır. Tam ekran oyunlar kendiliğinden algılanır; çerçevesiz pencerede oynanan oyunun .exe adını buraya ekle. Virgülle ayır."
              >
                <input className="input" value={s.values.heavy_apps ?? ""} onChange={(e) => s.set("heavy_apps", e.target.value)} />
              </Field>
              <Toggle
                label="Hazır senaryoda onay sorma (hikaye, storyboard, önerilen müzik ve üretim kendiliğinden ilerler)"
                checked={s.values.auto_approve !== "false"}
                onChange={(v) => s.set("auto_approve", String(v))}
              />
              <Toggle
                label="İngilizce videolara kelime ve kapanış kartı ekle (Remotion)"
                checked={s.values.intro_cards !== "false"}
                onChange={(v) => s.set("intro_cards", String(v))}
              />
              <Toggle
                label="Videonun başına kanca (LATER IN THIS EPISODE...) ve açılış kartı ekle (kapalıysa video doğrudan hikayeyle başlar)"
                checked={s.values.opening === "true"}
                onChange={(v) => s.set("opening", String(v))}
              />
              <Toggle
                label="Kuyruk bitince bilgisayarı kapat"
                checked={s.values.shutdown_when_done === "true"}
                onChange={(v) => s.set("shutdown_when_done", String(v))}
              />
              <div className="grid grid-cols-3 gap-4">
                <Field label="Şu saatte dur ve kapat" hint="O anki adım biter, sonra kapanır. Boş bırakırsan kapalı.">
                  <input type="time" className="input" value={s.values.stop_at_time ?? ""} onChange={(e) => s.set("stop_at_time", e.target.value)} />
                </Field>
                <Field label="Isı molası: kaç video klipte bir" hint="Kamera hareketi sahneleri sayılmaz. 0 = kapalı.">
                  <input
                    type="number"
                    min={0}
                    className="input"
                    value={s.values.thermal_break_every ?? ""}
                    onChange={(e) => s.set("thermal_break_every", e.target.value)}
                  />
                </Field>
                <Field label="Mola süresi (dk)">
                  <input
                    type="number"
                    min={1}
                    className="input"
                    value={s.values.thermal_break_minutes ?? ""}
                    onChange={(e) => s.set("thermal_break_minutes", e.target.value)}
                  />
                </Field>
              </div>
            </Card>
          </>
        )}
      </SettingsForm>
    </>
  );
}
