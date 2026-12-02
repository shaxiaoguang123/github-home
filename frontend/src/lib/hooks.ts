import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api, ApiError } from "./api";
import { useUI } from "./store";
export function useDebounce<T>(value: T, delay = 250) {
  const [v, setV] = useState(value);
  useEffect(() => {
    const t = setTimeout(() => setV(value), delay);
    return () => clearTimeout(t);
  }, [value, delay]);
  return v;
}
export function useAuth() {
  return useQuery({
    queryKey: ["auth"],
    queryFn: async ({ signal }) => {
      try {
        return await api("/auth/me", { signal });
      } catch (error) {
        if (error instanceof ApiError && error.status === 401) return null;
        throw error;
      }
    },
    retry: false,
    staleTime: 60_000,
  });
}
export function currentTimezone() {
  return useUI.getState().timezone || "Asia/Shanghai";
}
export function todayISO(now: Date = new Date(), timezone = currentTimezone()) {
  return new Intl.DateTimeFormat("en-CA", {
    timeZone: timezone,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(now);
}
export function dateLabel(value: string | undefined, time = false) {
  if (!value) return "—";
  const civil = /^\d{4}-\d{2}-\d{2}$/.test(value);
  return new Intl.DateTimeFormat("zh-CN", {
    month: "short",
    day: "numeric",
    timeZone: civil ? "UTC" : currentTimezone(),
    ...(time ? ({ hour: "2-digit", minute: "2-digit" } as const) : {}),
  }).format(new Date(civil ? value + "T12:00:00Z" : value));
}
export function zonedInput(value: string, timezone = currentTimezone()) {
  const parts = new Intl.DateTimeFormat("sv-SE", {
    timeZone: timezone,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  }).formatToParts(new Date(value));
  const get = (k: string) => parts.find((p) => p.type === k)?.value;
  return `${get("year")}-${get("month")}-${get("day")}T${get("hour")}:${get("minute")}`;
}
export function zonedToISO(value: string, timezone = currentTimezone()) {
  const initial = Date.parse(value + "Z");
  if (!Number.isFinite(initial)) throw new Error("请输入有效的日期与时间");
  let result = initial;
  for (let i = 0; i < 3; i++) {
    const wall = Date.parse(
      zonedInput(new Date(result).toISOString(), timezone) + "Z",
    );
    result += initial - wall;
  }
  const out = new Date(result).toISOString();
  if (zonedInput(out, timezone) !== value)
    throw new Error("该时间在所选时区不存在，请调整");
  return out;
}
export function formatTime(seconds: number) {
  const s = Math.max(0, Math.floor(seconds));
  return `${Math.floor(s / 3600)
    .toString()
    .padStart(2, "0")}:${Math.floor((s / 60) % 60)
    .toString()
    .padStart(2, "0")}:${(s % 60).toString().padStart(2, "0")}`;
}
export function safeUrl(url: string | undefined) {
  if (!url) return undefined;
  try {
    const u = new URL(url, window.location.origin);
    return ["http:", "https:", "mailto:"].includes(u.protocol)
      ? url
      : undefined;
  } catch {
    return undefined;
  }
}
