"use client";

import { useCallback, useEffect, useState } from "react";
import { api } from "./api";

const message = (e: unknown) => (e instanceof Error ? e.message : String(e));

/** Bir API adresini yükler; pollMs verilirse düzenli yeniler. path null ise bekler. */
export function useLoad<T>(path: string | null, pollMs?: number) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);

  const reload = useCallback(async () => {
    if (!path) return;
    try {
      setData(await api.get<T>(path));
      setError(null);
    } catch (e) {
      setError(message(e));
    }
  }, [path]);

  useEffect(() => {
    if (!path) return;
    let alive = true;
    const load = () =>
      api.get<T>(path).then(
        (d) => {
          if (!alive) return;
          setData(d);
          setError(null);
        },
        (e) => alive && setError(message(e)),
      );
    void load();
    const timer = pollMs ? setInterval(load, pollMs) : undefined;
    return () => {
      alive = false;
      clearInterval(timer);
    };
  }, [path, pollMs]);

  return { data, setData, error, reload };
}
