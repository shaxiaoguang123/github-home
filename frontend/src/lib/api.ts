import { QueryClient } from "@tanstack/react-query";
import {
  activeDraftSession,
  beginDraftSession,
  endDraftSession,
} from "./privateDrafts";
let csrfToken = "";
export const queryClient = new QueryClient({
  defaultOptions: {
    queries: { staleTime: 15_000, retry: 1, refetchOnWindowFocus: false },
  },
});
export function setCsrf(token: string) {
  csrfToken = token;
}
export class ApiError extends Error {
  status: number;
  detail?: { content_id?: number; current_version?: number };
  constructor(
    message: string,
    status: number,
    detail?: { content_id?: number; current_version?: number },
  ) {
    super(message);
    this.status = status;
    this.detail = detail;
  }
}
export async function api<T = any>(
  path: string,
  options: RequestInit = {},
): Promise<T> {
  const startedIn = activeDraftSession();
  const headers = new Headers(options.headers);
  if (options.body && !(options.body instanceof FormData))
    headers.set("Content-Type", "application/json");
  if (
    options.method &&
    !["GET", "HEAD", "OPTIONS"].includes(options.method.toUpperCase())
  )
    headers.set("X-CSRF-Token", csrfToken);
  const response = await fetch("/api" + path, {
    ...options,
    headers,
    credentials: "same-origin",
  });
  if (!response.ok) {
    let message = "请求失败，请重试";
    let detail;
    try {
      const err = await response.json();
      detail = err.detail;
      message = Array.isArray(err.detail)
        ? err.detail
            .slice(0, 3)
            .map((item: { loc?: unknown[]; msg?: string }) =>
              [item.loc?.slice(1).join("."), item.msg]
                .filter(Boolean)
                .join(" · "),
            )
            .join("，")
        : typeof err.detail === "string"
          ? err.detail
          : err.detail?.message ||
            err.message ||
            JSON.stringify(err.detail || err);
    } catch {
      /* Non-JSON failures use the fallback message. */
    }
    if (
      response.status === 401 &&
      startedIn === activeDraftSession() &&
      (startedIn || path === "/auth/me") &&
      path !== "/auth/login"
    ) {
      setCsrf("");
      endDraftSession();
      queryClient.setQueryData(["auth"], null);
    }
    throw new ApiError(message, response.status, detail);
  }
  if (response.status === 204) return undefined as T;
  const data = await response.json();
  if (
    path === "/auth/me" &&
    startedIn !== activeDraftSession() &&
    data.draft_scope !== activeDraftSession()
  )
    throw new DOMException("会话已更换", "AbortError");
  if (data?.csrf_token) {
    setCsrf(data.csrf_token);
    if (data.draft_scope) beginDraftSession(data.draft_scope);
  }
  if (
    startedIn === activeDraftSession() &&
    (path === "/auth/logout" || path === "/backup/restore")
  ) {
    setCsrf("");
    endDraftSession();
  }
  return data as T;
}
export const post = <T = any>(path: string, body?: any) =>
  api<T>(path, {
    method: "POST",
    body: body === undefined ? undefined : JSON.stringify(body),
  });
export const patch = <T = any>(path: string, body: any) =>
  api<T>(path, { method: "PATCH", body: JSON.stringify(body) });
export const put = <T = any>(path: string, body: any) =>
  api<T>(path, { method: "PUT", body: JSON.stringify(body) });
export const del = <T = any>(path: string) =>
  api<T>(path, { method: "DELETE" });
export function params(data: Record<string, any>) {
  const q = new URLSearchParams();
  Object.entries(data).forEach(([k, v]) => {
    if (v !== undefined && v !== null && v !== "") q.set(k, String(v));
  });
  return q.toString();
}
export async function upload(
  file: File,
  path = "/files",
  onProgress?: (v: number) => void,
  intakeId?: number,
): Promise<any> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", "/api" + path);
    xhr.withCredentials = true;
    xhr.setRequestHeader("X-CSRF-Token", csrfToken);
    if (intakeId) xhr.setRequestHeader("X-Intake-File", String(intakeId));
    xhr.upload.onprogress = (e) => {
      if (e.lengthComputable)
        onProgress?.(Math.round((e.loaded / e.total) * 100));
    };
    xhr.onload = () => {
      try {
        const data = JSON.parse(xhr.responseText);
        if (xhr.status >= 200 && xhr.status < 300) resolve(data);
        else reject(new ApiError(data.detail || "上传失败", xhr.status));
      } catch {
        reject(new Error("上传响应格式错误"));
      }
    };
    xhr.onerror = () => reject(new Error("网络连接失败"));
    const fd = new FormData();
    fd.append("file", file);
    xhr.send(fd);
  });
}
export async function download(path: string, filename?: string) {
  const response = await fetch("/api" + path, { credentials: "same-origin" });
  if (!response.ok) throw new Error("下载失败");
  const blob = await response.blob();
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download =
    filename ||
    response.headers
      .get("content-disposition")
      ?.match(/filename="?([^";]+)"?/)?.[1] ||
    "export";
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}
export const refresh = (...families: string[]) =>
  queryClient.invalidateQueries(
    families.length
      ? { predicate: (q) => families.includes(String(q.queryKey[0])) }
      : undefined,
  );
