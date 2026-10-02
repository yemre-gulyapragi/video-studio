"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

const ITEMS = [
  { href: "/", label: "Workflow oluştur" },
  { href: "/dashboard/", label: "Dashboard" },
  { href: "/characters/", label: "Karakter Kütüphanesi" },
  { href: "/music/", label: "Müzik Kütüphanesi" },
  { href: "/queue/", label: "Üretim Kuyruğu" },
  { href: "/api-settings/", label: "API / Motor Ayarları" },
  { href: "/settings/", label: "Ayarlar" },
];

export default function Sidebar() {
  const pathname = usePathname().replace(/\/+$/, "") || "/";
  const isActive = (href: string) => {
    const base = href.replace(/\/+$/, "") || "/";
    if (base === "/") return pathname === "/" || pathname.startsWith("/workflows");
    return pathname === base || pathname.startsWith(`${base}/`);
  };

  return (
    <nav className="flex w-60 shrink-0 flex-col gap-1 border-r border-slate-800 bg-slate-950 px-3 py-6">
      <div className="mb-6 px-3 text-lg font-semibold tracking-tight">Video Studio</div>
      {ITEMS.map((item) => (
        <Link
          key={item.href}
          href={item.href}
          className={`rounded-md px-3 py-2 text-sm ${
            isActive(item.href) ? "bg-indigo-500/15 text-indigo-200" : "text-slate-300 hover:bg-slate-800"
          }`}
        >
          {item.label}
        </Link>
      ))}
      <div className="mt-auto px-3 text-xs text-slate-500">Faz 8 · bulut imajı ve LoRA</div>
    </nav>
  );
}
