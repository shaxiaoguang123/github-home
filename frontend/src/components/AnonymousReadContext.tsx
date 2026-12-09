import { createContext, useContext, useEffect, useState } from "react";

// A visitor preview must not inherit the administrator's attachment access.
export const AnonymousReadContext = createContext(false);
export function anonymousApiPath(value?: string) {
  if (!value) return null;
  try {
    const url = new URL(value, window.location.origin);
    return url.origin === window.location.origin &&
      url.pathname.startsWith("/api/")
      ? url.pathname
      : null;
  } catch {
    return null;
  }
}
export function anonymousFilePath(value?: string) {
  const path = anonymousApiPath(value);
  return path && /^\/api\/files\/\d+\/download$/.test(path) ? path : null;
}

export function useAnonymousImage(src?: string) {
  const anonymous = useContext(AnonymousReadContext);
  const [resource, setResource] = useState<{
    source: string;
    url: string;
  } | null>(null);
  const [failedSource, setFailedSource] = useState<string | null>(null);
  useEffect(() => {
    if (!anonymous || !src) return;
    const path = anonymousFilePath(src);
    if (!path) return;
    const controller = new AbortController();
    let objectUrl = "";
    void fetch(path, {
      credentials: "omit",
      cache: "no-store",
      signal: controller.signal,
    })
      .then(async (response) => {
        if (
          !response.ok ||
          !response.headers.get("content-type")?.startsWith("image/")
        )
          throw new Error("访客无法读取图片");
        const blob = await response.blob();
        if (controller.signal.aborted) return;
        objectUrl = URL.createObjectURL(blob);
        setResource({ source: src, url: objectUrl });
      })
      .catch(() => {
        if (!controller.signal.aborted) setFailedSource(src);
      });
    return () => {
      controller.abort();
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [anonymous, src]);
  return {
    anonymous,
    url: anonymous
      ? resource && resource.source === src
        ? resource.url
        : undefined
      : src,
    failed: anonymous && (!anonymousFilePath(src) || failedSource === src),
  };
}
