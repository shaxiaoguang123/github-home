import { useSyncExternalStore } from "react";
import { create } from "zustand";
type Theme = "light" | "dark" | "system";
export function resolvedTheme(t: Theme) {
  return t === "system"
    ? window.matchMedia("(prefers-color-scheme: dark)").matches
      ? "dark"
      : "light"
    : t;
}
export const useUI = create<{
  theme: Theme;
  setTheme: (t: Theme) => void;
  command: boolean;
  setCommand: (v: boolean) => void;
  sidebar: boolean;
  setSidebar: (v: boolean) => void;
  focus: boolean;
  setFocus: (v: boolean) => void;
  timezone: string;
  setTimezone: (v: string) => void;
  motion: string;
  setMotion: (v: string) => void;
}>((set) => ({
  theme: (localStorage.getItem("margin-theme") as Theme) || "system",
  setTheme: (theme) => {
    localStorage.setItem("margin-theme", theme);
    document.documentElement.dataset.theme = resolvedTheme(theme);
    set({ theme });
  },
  command: false,
  setCommand: (command) => set({ command }),
  sidebar: true,
  setSidebar: (sidebar) => set({ sidebar }),
  focus: false,
  setFocus: (focus) => set({ focus }),
  timezone: "Asia/Shanghai",
  setTimezone: (timezone) => set({ timezone }),
  motion: "standard",
  setMotion: (motion) => {
    document.documentElement.dataset.motion = motion;
    set({ motion });
  },
}));
function subscribeSystemTheme(listener: () => void) {
  const media = window.matchMedia("(prefers-color-scheme: dark)");
  media.addEventListener("change", listener);
  return () => media.removeEventListener("change", listener);
}
export function useResolvedTheme() {
  const theme = useUI((s) => s.theme);
  return useSyncExternalStore(subscribeSystemTheme, () => resolvedTheme(theme));
}
export const useToasts = create<{
  items: { id: number; text: string; error?: boolean }[];
  add: (text: string, error?: boolean) => void;
  remove: (id: number) => void;
}>((set) => ({
  items: [],
  add: (text, error) => {
    const id = Date.now() + Math.random();
    set((s) => ({ items: [...s.items, { id, text, error }] }));
    setTimeout(
      () => set((s) => ({ items: s.items.filter((t) => t.id !== id) })),
      4500,
    );
  },
  remove: (id) => set((s) => ({ items: s.items.filter((t) => t.id !== id) })),
}));
export const toast = (text: string, error = false) =>
  useToasts.getState().add(text, error);
export function errorToast(err: unknown) {
  toast(err instanceof Error ? err.message : "操作失败，请重试", true);
}
