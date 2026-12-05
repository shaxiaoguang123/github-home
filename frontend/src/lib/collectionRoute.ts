import { useEffect, useRef } from "react";
import {
  useLocation,
  useNavigationType,
  useSearchParams,
} from "react-router-dom";
const offsets = new Map<string, number>();
const positive = (value: string | null) =>
  value && /^\d{1,9}$/.test(value) && Number(value) > 0 ? Number(value) : null;
export function parseCollectionRoute(url: URLSearchParams) {
  function choice(key: string, allowed: string[], fallback = "") {
    const value = url.get(key);
    return value && allowed.includes(value) ? value : fallback;
  }
  return {
    q: (url.get("q") || "").slice(0, 200),
    category: positive(url.get("category_id")),
    difficulty: choice("difficulty", ["easy", "medium", "hard"]),
    mastery: choice("mastery", ["0", "1", "2", "3"]),
    frequency: choice("frequency", ["1", "2", "3", "4", "5"]),
    tag: (url.get("tag") || "").slice(0, 80),
    status: choice("status", ["draft", "published", "archived"]),
    visibility: choice("visibility", ["private", "public"]),
    sort: choice(
      "sort",
      [
        "updated_at",
        "created_at",
        "sort_order",
        "title",
        "difficulty",
        "mastery",
        "frequency",
      ],
      "updated_at",
    ),
    page: positive(url.get("page")) || 1,
    trash: url.get("deleted") === "true",
    item: positive(url.get("item")),
  };
}
export function useCollectionRoute() {
  const [url, setUrl] = useSearchParams();
  function change(key: string, value: string | number | null | boolean) {
    const next = new URLSearchParams(url);
    if (
      !value ||
      (key === "page" && value === 1) ||
      (key === "sort" && value === "updated_at")
    )
      next.delete(key);
    else next.set(key, String(value));
    if (key !== "page" && key !== "item") next.delete("page");
    if (key !== "item") next.delete("item");
    setUrl(next, { replace: key !== "page", preventScrollReset: true });
  }
  return {
    ...parseCollectionRoute(url),
    change,
  };
}
export function useCollectionScroll(ready: boolean) {
  const loc = useLocation(),
    action = useNavigationType(),
    restored = useRef("");
  function remember() {
    if (offsets.size >= 80) offsets.delete(offsets.keys().next().value!);
    offsets.set(loc.key, window.scrollY);
    return { collection: loc.pathname + loc.search, collectionKey: loc.key };
  }
  useEffect(() => {
    if (!ready || restored.current === loc.key) return;
    const key = action === "POP" ? loc.key : loc.state?.collectionKey;
    const offset = offsets.get(key);
    if (!offset) return;
    const frame = requestAnimationFrame(() => {
      window.scrollTo({ top: offset, behavior: "instant" });
      restored.current = loc.key;
    });
    return () => cancelAnimationFrame(frame);
  }, [ready, action, loc.key, loc.state]);
  return remember;
}
export function collectionBack(state: unknown, fallback: string) {
  const from = state as { collection?: string; collectionKey?: string } | null;
  if (
    from &&
    typeof from.collection === "string" &&
    /^\/workspace\/(?:content\/[a-z]+|favorites|wrong|notebooks|saved-notes)(?:\?[^#]*)?$/.test(
      from.collection,
    )
  ) {
    return {
      to: from.collection,
      state: { collectionKey: from.collectionKey },
    };
  }
  return { to: fallback };
}
