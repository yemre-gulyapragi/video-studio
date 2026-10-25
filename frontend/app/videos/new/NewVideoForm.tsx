"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { useState } from "react";
import { Button, Card, ErrorText, Field, MissingList, PageHeader } from "@/components/ui";
import { api } from "@/lib/api";
import type { Video, Workflow } from "@/lib/types";
import { useLoad } from "@/lib/useLoad";

export default function NewVideoForm() {
  const router = useRouter();
  const workflowId = useSearchParams().get("workflow");
  const { data: wf } = useLoad<Workflow>(workflowId ? `/api/workflows/${workflowId}` : null);

  const [bulk, setBulk] = useState(false);
  const [topic, setTopic] = useState("");
  const [topics, setTopics] = useState("");
  const [storyMode, setStoryMode] = useState<"ai" | "manuel" | "senaryo">("ai");
  const [manualStory, setManualStory] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [check, setCheck] = useState<{ problems: string[]; fix_prompt: string } | null>(null);
  const [copied, setCopied] = useState(false);

  if (!workflowId) return <p className="text-sm text-slate-400">Workflow seçilmedi.</p>;
  if (!wf) return <p className="text-sm text-slate-400">Yükleniyor...</p>;

  const submit = async () => {
    try {
      setError(null);
      if (bulk) {
        await api.post<Video[]>("/api/videos/bulk", {
          workflow_id: wf.id,
          topics: topics.split("\n"),
          story_mode: "ai",
        });
        router.push("/queue/");
      } else {
        const v = await api.post<Video>("/api/videos", {
          workflow_id: wf.id,
          topic,
          story_mode: storyMode,
          manual_story: storyMode === "ai" ? "" : manualStory,
        });
        router.push(`/videos/view/?id=${v.id}`);
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  };

  const runCheck = async () => {
    try {
      setError(null);
      setCopied(false);
      setCheck(await api.post("/api/videos/check-scenario", { workflow_id: wf.id, manual_story: manualStory }));
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  };

  const ready = bulk
    ? topics.trim()
    : storyMode === "senaryo"
      ? manualStory.trim()
      : topic.trim() && (storyMode === "ai" || manualStory.trim());

  return (
    <>
      <PageHeader title={`Yeni video · ${wf.name}`} />
      {wf.missing.length > 0 && (
        <div className="mb-4">
          <MissingList missing={wf.missing} title="Workflow eksik, video başlatılamaz" />
        </div>
      )}
      <Card className="flex max-w-3xl flex-col gap-4">
        <div className="flex gap-2">
          <Button variant={bulk ? "ghost" : "primary"} onClick={() => setBulk(false)}>
            Tek konu
          </Button>
          <Button variant={bulk ? "primary" : "ghost"} onClick={() => setBulk(true)}>
            Toplu konu
          </Button>
        </div>

        {bulk ? (
          <Field
            label="Konular"
            hint="Her satır bir konu. Gemini hikayeleri sırayla yazar; her biri ayrı ayrı Onay 1 ve Onay 2 bekler."
          >
            <textarea rows={8} className="input" value={topics} onChange={(e) => setTopics(e.target.value)} />
          </Field>
        ) : (
          <>
            <Field label="Konu" hint={storyMode === "senaryo" ? "Boş bırakılırsa senaryonun başlığı kullanılır." : undefined}>
              <input className="input" value={topic} onChange={(e) => setTopic(e.target.value)} />
            </Field>
            <Field label="Hikaye modu">
              <select className="input" value={storyMode} onChange={(e) => setStoryMode(e.target.value as "ai" | "manuel" | "senaryo")}>
                <option value="ai">Yapay zeka yazar (Gemini)</option>
                <option value="manuel">Kendim yazarım</option>
                <option value="senaryo">Hazır senaryo yapıştır (JSON)</option>
              </select>
            </Field>
            {storyMode === "senaryo" && (
              <Field
                label="Senaryo"
                hint="Senaristin verdiği JSON'u olduğu gibi yapıştır (```json bloğu da olur). Gemini hikaye yazmaz; çekimler, kadraj, hareket, kanca ve YouTube metni senaryodan alınır. İki parça varsa ikisini art arda yapıştır."
              >
                <textarea
                  rows={14}
                  className="input font-mono text-xs"
                  value={manualStory}
                  onChange={(e) => {
                    setManualStory(e.target.value);
                    setCheck(null);
                  }}
                />
              </Field>
            )}
            {storyMode === "senaryo" && (
              <div className="flex flex-col gap-2">
                <div>
                  <Button variant="ghost" onClick={runCheck} disabled={!manualStory.trim()}>
                    Senaryoyu kontrol et
                  </Button>
                </div>
                {check && check.problems.length === 0 && (
                  <p className="text-sm text-emerald-400">Senaryo kurallara uyuyor.</p>
                )}
                {check && check.problems.length > 0 && (
                  <div className="flex flex-col gap-2 rounded-lg border border-amber-500/40 p-3">
                    <p className="text-sm text-amber-300">
                      {check.problems.length} uyarı. Düzeltme metnini kopyalayıp Claude&apos;a yapıştır; yine de devam edebilirsin.
                    </p>
                    <ul className="list-disc pl-5 text-xs text-slate-300">
                      {check.problems.map((p, i) => (
                        <li key={i}>{p}</li>
                      ))}
                    </ul>
                    <div>
                      <Button
                        variant="ghost"
                        onClick={async () => {
                          await navigator.clipboard.writeText(check.fix_prompt);
                          setCopied(true);
                        }}
                      >
                        {copied ? "Kopyalandı" : "Düzeltme metnini kopyala"}
                      </Button>
                    </div>
                  </div>
                )}
              </div>
            )}
            {storyMode === "manuel" && (
              <Field
                label="Hikayen"
                hint="Gemini olay örgüsüne ve repliklere dokunmadan sahnelere böler; gerekirse süreye sığdırmak için kısaltır."
              >
                <textarea rows={10} className="input" value={manualStory} onChange={(e) => setManualStory(e.target.value)} />
              </Field>
            )}
          </>
        )}
        <ErrorText error={error} />
        <div>
          <Button onClick={submit} disabled={!ready || wf.missing.length > 0}>
            {bulk ? "Konuları kuyruğa ekle" : "Hikayeyi hazırla"}
          </Button>
        </div>
      </Card>
    </>
  );
}
