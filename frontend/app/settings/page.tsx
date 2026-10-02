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
                  Kaydedilir. Arka plan modu, zamanlı kapanma ve ısı molası üretime henüz bağlı değil.
                </p>
              </div>
              <Toggle
                label="Arka plan modu (ekran kartını tam kullanma, oyun açılınca duraklat)"
                checked={s.values.background_mode === "true"}
                onChange={(v) => s.set("background_mode", String(v))}
              />
              <Toggle
                label="Kuyruk bitince bilgisayarı kapat"
                checked={s.values.shutdown_when_done === "true"}
                onChange={(v) => s.set("shutdown_when_done", String(v))}
              />
              <div className="grid grid-cols-3 gap-4">
                <Field label="Şu saatte dur ve kapat" hint="Boş bırakırsan kapalı.">
                  <input type="time" className="input" value={s.values.stop_at_time ?? ""} onChange={(e) => s.set("stop_at_time", e.target.value)} />
                </Field>
                <Field label="Isı molası: kaç klipte bir">
                  <input
                    type="number"
                    min={1}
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
