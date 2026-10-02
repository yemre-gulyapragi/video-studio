"use client";

import Link from "next/link";
import type { ButtonHTMLAttributes, ReactNode } from "react";
import type { Missing } from "@/lib/types";

export function PageHeader({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="mb-6 flex items-center justify-between gap-4">
      <h1 className="text-2xl font-semibold">{title}</h1>
      <div className="flex gap-2">{children}</div>
    </div>
  );
}

export function Card({ children, className = "" }: { children: ReactNode; className?: string }) {
  return <div className={`rounded-lg border border-slate-800 bg-slate-900/60 p-5 ${className}`}>{children}</div>;
}

type Variant = "primary" | "ghost" | "danger";
type ButtonProps = ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant };

const VARIANTS: Record<Variant, string> = {
  primary: "bg-indigo-500 text-white hover:bg-indigo-400",
  ghost: "border border-slate-700 text-slate-200 hover:bg-slate-800",
  danger: "border border-rose-800 text-rose-300 hover:bg-rose-950",
};
const BASE = "inline-block rounded-md px-4 py-2 text-sm font-medium";

export function Button({ variant = "primary", className = "", ...props }: ButtonProps) {
  return (
    <button
      className={`${BASE} disabled:cursor-not-allowed disabled:opacity-40 ${VARIANTS[variant]} ${className}`}
      {...props}
    />
  );
}

export function LinkButton({
  href,
  variant = "primary",
  disabled = false,
  children,
}: {
  href: string;
  variant?: Variant;
  disabled?: boolean;
  children: ReactNode;
}) {
  if (disabled) {
    return (
      <span aria-disabled className={`${BASE} cursor-not-allowed opacity-40 ${VARIANTS[variant]}`}>
        {children}
      </span>
    );
  }
  return (
    <Link href={href} className={`${BASE} ${VARIANTS[variant]}`}>
      {children}
    </Link>
  );
}

export function Field({
  label,
  error,
  hint,
  children,
}: {
  label: string;
  error?: boolean;
  hint?: string;
  children: ReactNode;
}) {
  return (
    <label className="flex flex-col gap-1.5">
      <span className={`text-sm ${error ? "text-rose-400" : "text-slate-300"}`}>
        {label}
        {error && " · eksik"}
      </span>
      {children}
      {hint && <span className="text-xs text-slate-500">{hint}</span>}
    </label>
  );
}

export function MissingList({ missing, title = "Eksik alanlar" }: { missing: Missing[]; title?: string }) {
  if (!missing.length) {
    return (
      <div className="rounded-md border border-emerald-800 bg-emerald-950/40 px-4 py-3 text-sm text-emerald-300">
        Tüm zorunlu alanlar tamam.
      </div>
    );
  }
  return (
    <div className="rounded-md border border-rose-800 bg-rose-950/40 px-4 py-3 text-sm text-rose-300">
      <div className="mb-1 font-medium">
        {title} ({missing.length})
      </div>
      <ul className="list-inside list-disc space-y-0.5">
        {missing.map((m) => (
          <li key={m.field}>{m.label}</li>
        ))}
      </ul>
    </div>
  );
}

const STATUS_COLORS: Record<string, string> = {
  hikaye_yaziliyor: "bg-indigo-500/20 text-indigo-300",
  hikaye_hatasi: "bg-rose-500/15 text-rose-300",
  hikaye_onayi: "bg-amber-500/15 text-amber-300",
  gorsel_uretiliyor: "bg-indigo-500/20 text-indigo-300",
  gorsel_hatasi: "bg-rose-500/15 text-rose-300",
  storyboard_onayi: "bg-amber-500/15 text-amber-300",
  muzik_bekliyor: "bg-amber-500/15 text-amber-300",
  hazir: "bg-sky-500/15 text-sky-300",
  buluta_gonderildi: "bg-violet-500/20 text-violet-300",
  kuyrukta: "bg-slate-500/20 text-slate-300",
  uretiliyor: "bg-indigo-500/20 text-indigo-300",
  duraklatildi: "bg-slate-500/20 text-slate-400",
  yarim_kaldi: "bg-amber-500/15 text-amber-300",
  tamamlandi: "bg-emerald-500/15 text-emerald-300",
  iptal: "bg-slate-700/40 text-slate-500",
  hata: "bg-rose-500/15 text-rose-300",
};

export function StatusBadge({ status, label }: { status: string; label: string }) {
  return (
    <span className={`rounded-full px-2.5 py-0.5 text-xs ${STATUS_COLORS[status] ?? "bg-slate-800"}`}>{label}</span>
  );
}

export function ErrorText({ error }: { error: string | null }) {
  return error ? <p className="text-sm text-rose-400">{error}</p> : null;
}

export function Progress({ value }: { value: number }) {
  return (
    <div className="h-2 w-full overflow-hidden rounded-full bg-slate-800">
      <div className="h-full bg-indigo-500 transition-all" style={{ width: `${Math.round(value * 100)}%` }} />
    </div>
  );
}
