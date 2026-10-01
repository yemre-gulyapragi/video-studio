"use client";

import Link from "next/link";
import { Card, LinkButton, PageHeader } from "@/components/ui";
import { fileUrl } from "@/lib/api";
import type { Character } from "@/lib/types";
import { useLoad } from "@/lib/useLoad";

export default function CharactersPage() {
  const { data: characters } = useLoad<Character[]>("/api/characters");

  return (
    <>
      <PageHeader title="Karakter Kütüphanesi">
        <LinkButton href="/characters/edit/">Yeni karakter</LinkButton>
      </PageHeader>
      {characters?.length === 0 && (
        <Card className="text-sm text-slate-400">
          Henüz karakter yok. Bir karakterin tam sayılması için referans görsel, sabit tarif ve ses gerekir.
        </Card>
      )}
      <div className="grid grid-cols-4 gap-4">
        {characters?.map((c) => (
          <Link key={c.id} href={`/characters/edit/?id=${c.id}`}>
            <Card className="flex h-full flex-col gap-3 hover:border-slate-600">
              <div className="aspect-square overflow-hidden rounded-md bg-slate-800">
                {c.images[0] && (
                  // eslint-disable-next-line @next/next/no-img-element
                  <img src={fileUrl(c.images[0].path)} alt={c.name} className="h-full w-full object-cover" />
                )}
              </div>
              <div className="font-medium">{c.name || "(adsız)"}</div>
              {c.missing.length ? (
                <div className="text-xs text-rose-400">Eksik: {c.missing.join(", ")}</div>
              ) : (
                <div className="text-xs text-emerald-400">Kilitlenmeye hazır</div>
              )}
              <div className="mt-auto text-xs text-slate-500">{c.workflow_ids.length} workflow&apos;da</div>
            </Card>
          </Link>
        ))}
      </div>
    </>
  );
}
