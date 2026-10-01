"use client";

import { useEffect, useState, type ReactNode } from "react";
import { Button, ErrorText } from "@/components/ui";
import { api } from "@/lib/api";
import type { SettingsView } from "@/lib/types";

export type SettingsApi = {
  values: Record<string, string>;
  secretSet: Record<string, boolean>;
  set: (key: string, value: string) => void;
  clear: (key: string) => void;
};

/** API / Motor Ayarları ve Ayarlar sayfalarının ortak kaydetme mantığı. */
export default function SettingsForm({ children }: { children: (s: SettingsApi) => ReactNode }) {
  const [values, setValues] = useState<Record<string, string>>({});
  const [secretSet, setSecretSet] = useState<Record<string, boolean>>({});
  const [toClear, setToClear] = useState<string[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [status, setStatus] = useState<string | null>(null);

  const apply = (view: SettingsView) => {
    setValues(view.values);
    setSecretSet(view.secret_set);
    setToClear([]);
  };

  useEffect(() => {
    void api.get<SettingsView>("/api/settings").then(apply);
  }, []);

  const save = async () => {
    try {
      setError(null);
      apply(await api.put<SettingsView>("/api/settings", { values, clear: toClear }));
      setStatus("Kaydedildi.");
      setTimeout(() => setStatus(null), 2000);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  };

  const ctx: SettingsApi = {
    values,
    secretSet,
    set: (key, value) => setValues((v) => ({ ...v, [key]: value })),
    clear: (key) => {
      setToClear((c) => [...c, key]);
      setSecretSet((s) => ({ ...s, [key]: false }));
    },
  };

  return (
    <div className="flex max-w-3xl flex-col gap-6">
      {children(ctx)}
      <div className="flex items-center gap-3">
        <Button onClick={save}>Kaydet</Button>
        {status && <span className="text-sm text-emerald-400">{status}</span>}
        <ErrorText error={error} />
      </div>
    </div>
  );
}

export function SecretInput({ s, name, placeholder }: { s: SettingsApi; name: string; placeholder?: string }) {
  return (
    <div className="flex gap-2">
      <input
        type="password"
        autoComplete="off"
        className="input"
        value={s.values[name] ?? ""}
        placeholder={s.secretSet[name] ? "Kayıtlı. Değiştirmek için yeni değer yaz." : placeholder}
        onChange={(e) => s.set(name, e.target.value)}
      />
      {s.secretSet[name] && (
        <Button type="button" variant="ghost" onClick={() => s.clear(name)}>
          Sil
        </Button>
      )}
    </div>
  );
}
