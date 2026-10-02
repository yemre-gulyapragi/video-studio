"use client";

import { useState, type ReactNode } from "react";
import { Button, ErrorText } from "@/components/ui";
import { api } from "@/lib/api";
import type { PowerStatus } from "@/lib/types";
import { useLoad } from "@/lib/useLoad";

const BOX = {
  amber: "border-amber-800 bg-amber-950/40 text-amber-200",
  rose: "border-rose-800 bg-rose-950/40 text-rose-200",
  slate: "border-slate-700 bg-slate-900/60 text-slate-300",
};

function Row({ tone, children }: { tone: keyof typeof BOX; children: ReactNode }) {
  return <div className={`flex items-center gap-3 rounded-md border px-4 py-3 text-sm ${BOX[tone]}`}>{children}</div>;
}

/** Laptop işçisinin güç durumu: yarım kalan iş, mola, oyun, kapanma, şarj. Hiçbiri yoksa boş. */
export default function PowerBanner({ onChange }: { onChange?: () => void }) {
  const { data: power, setData, reload } = useLoad<PowerStatus>("/api/power", 3000);
  const [error, setError] = useState<string | null>(null);
  if (!power) return null;

  const call = async (path: string) => {
    try {
      setError(null);
      const next = await api.post<PowerStatus | { resumed: number }>(path);
      if ("hold" in next) setData(next);
      else await reload();
      onChange?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  };

  const rows = [];
  if (power.interrupted > 0) {
    rows.push(
      <Row key="yarim" tone="amber">
        <span className="flex-1">
          {power.interrupted} iş yarım kaldı (uygulama üretim sırasında kapanmış). Biten parçalar duruyor; kalan parçadan devam
          edilsin mi?
        </span>
        <Button className="shrink-0" onClick={() => call("/api/videos/resume-interrupted")}>
          Devam et
        </Button>
      </Row>,
    );
  }
  if (power.shutdown_pending) {
    rows.push(
      <Row key="kapan" tone="rose">
        <span className="flex-1">
          Bilgisayar yaklaşık {power.shutdown_left_sec} sn sonra kapanacak ({power.shutdown_reason}).
        </span>
        <Button variant="danger" className="shrink-0" onClick={() => call("/api/power/cancel-shutdown")}>
          Kapatmayı iptal et
        </Button>
      </Row>,
    );
  } else if (power.hold) {
    rows.push(
      <Row key="hold" tone="slate">
        <span className="flex-1">{power.hold_text}</span>
        {power.hold === "isi" && (
          <Button variant="ghost" className="shrink-0" onClick={() => call("/api/power/end-break")}>
            Molayı bitir
          </Button>
        )}
        {power.hold === "kapanis" && (
          <Button variant="ghost" className="shrink-0" onClick={() => call("/api/power/cancel-shutdown")}>
            Üretime devam et
          </Button>
        )}
      </Row>,
    );
  }
  if (power.on_battery && power.laptop_active > 0) {
    rows.push(
      <Row key="sarj" tone="amber">
        Şarj kablosu takılı değil{power.percent !== null ? ` (pil %${power.percent})` : ""}. Üretim pilde hem yavaşlar hem pili hızlı
        bitirir.
      </Row>,
    );
  }
  if (!rows.length && !error) return null;
  return (
    <div className="mb-6 flex flex-col gap-2">
      {rows}
      <ErrorText error={error} />
    </div>
  );
}
