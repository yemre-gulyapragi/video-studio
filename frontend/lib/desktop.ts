import { useSyncExternalStore } from "react";

// Electron preload'unun açtığı köprü. Tarayıcıda (next dev) yoktur.
type DesktopBridge = {
  pickFolder: () => Promise<string | null>;
  openPath: (path: string) => Promise<void>;
};

declare global {
  interface Window {
    desktop?: DesktopBridge;
  }
}

export const desktop = (): DesktopBridge | undefined =>
  typeof window === "undefined" ? undefined : window.desktop;

const noSubscribe = () => () => {};

/** Statik derlemede false, Electron içinde true döner; hydration uyuşmazlığı yaratmaz. */
export const useHasDesktop = () =>
  useSyncExternalStore(
    noSubscribe,
    () => Boolean(window.desktop),
    () => false,
  );
