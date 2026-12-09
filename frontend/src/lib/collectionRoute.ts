import { useEffect, useLayoutEffect, useRef } from "react";
import {
  useLocation,
  useNavigationType,
  useSearchParams,
  type NavigateOptions,
} from "react-router-dom";
const offsets = new Map<string, number>();
const privateCollection =
  /^\/workspace\/(?:content\/(?:question|note|article|algorithm|interview|project|page)|favorites|wrong|notebooks|saved-notes)$/;
const publicCollection =
  /^\/(?:projects|blog|notes|knowledge|algorithms|interviews|pages|categories|tags|archive)$/;

/** An explicit collection URL survives refresh, copied links and a new tab.
 * Do not accept arbitrary same-origin URLs: settings, auth and detail pages
 * are not collection return destinations. Nested returnTo values are removed.
 */
export function safeCollection(
  value: unknown,
  publicPage = false,
): string | null {
  if (
    typeof value !== "string" ||
    value.length > 4096 ||
    /[\\#]/.test(value) ||
    [...value].some(
      (character) =>
        character.charCodeAt(0) < 32 || character.charCodeAt(0) === 127,
    )
  )
    return null;
  const [path, query = ""] = value.split("?", 2);
  if (!(publicPage ? publicCollection : privateCollection).test(path))
    return null;
  const search = new URLSearchParams(query);
  search.delete("returnTo");
  return path + (search.size ? "?" + search.toString() : "");
}

export function withReturnTo(path: string, collection: string): string {
  const target = safeCollection(collection) || safeCollection(collection, true);
  if (!target) return path;
  const [pathname, query = ""] = path.split("?", 2);
  const search = new URLSearchParams(query);
  search.set("returnTo", target);
  return pathname + "?" + search.toString();
}

export function publicCollectionBack(search: string, fallback: string) {
  return (
    safeCollection(new URLSearchParams(search).get("returnTo"), true) ||
    fallback
  );
}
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
/** Accumulate user changes while React Router is transitioning. Its functional
 * search setter is not a queued React state setter: consecutive calls can all
 * receive the previous URL and silently overwrite a just-entered search term.
 */
export function useCollectionParams() {
  const [url, setUrl] = useSearchParams();
  const { pathname } = useLocation();
  const action = useNavigationType();
  const current = useRef({
    pathname,
    observed: url.toString(),
    value: url.toString(),
    pending: [] as string[],
  });
  useLayoutEffect(() => {
    const value = url.toString(),
      state = current.current;
    if (state.pathname === pathname && state.observed === value) return;
    const committed =
      action !== "POP" && state.pathname === pathname
        ? state.pending.indexOf(value)
        : -1;
    state.pathname = pathname;
    state.observed = value;
    if (committed === -1) {
      // A browser back/forward or independently opened collection replaces the
      // optimistic value; it must not inherit edits from the abandoned URL.
      state.pending = [];
      state.value = value;
    } else {
      state.pending.splice(0, committed + 1);
      state.value = state.pending.at(-1) ?? value;
    }
  }, [url, pathname, action]);
  function update(
    edit: (next: URLSearchParams) => void,
    options?: NavigateOptions,
  ) {
    const next = new URLSearchParams(current.current.value);
    edit(next);
    const value = next.toString();
    if (value === current.current.value) return;
    current.current.value = value;
    current.current.pending.push(value);
    setUrl(next, options);
  }
  return [url, update] as const;
}
export function useCollectionRoute() {
  const [url, update] = useCollectionParams();
  function change(key: string, value: string | number | null | boolean) {
    update(
      (next) => {
        if (
          !value ||
          (key === "page" && value === 1) ||
          (key === "sort" && value === "updated_at")
        )
          next.delete(key);
        else next.set(key, String(value));
        if (key !== "page" && key !== "item") next.delete("page");
        if (key !== "item") next.delete("item");
      },
      { replace: key !== "page", preventScrollReset: true },
    );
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
    offsets.set(loc.pathname + loc.search, window.scrollY);
    return { collection: loc.pathname + loc.search, collectionKey: loc.key };
  }
  useEffect(() => {
    if (!ready || restored.current === loc.key) return;
    const key = action === "POP" ? loc.key : loc.state?.collectionKey;
    const offset =
      offsets.get(key) ??
      (loc.state?.restoreCollection
        ? offsets.get(loc.pathname + loc.search)
        : undefined);
    if (offset === undefined) return;
    const frame = requestAnimationFrame(() => {
      window.scrollTo({ top: offset, behavior: "instant" });
      restored.current = loc.key;
    });
    return () => cancelAnimationFrame(frame);
  }, [ready, action, loc.key, loc.state, loc.pathname, loc.search]);
  return remember;
}
export function collectionBack(state: unknown, fallback: string, search = "") {
  const from = state as { collection?: string; collectionKey?: string } | null;
  const explicit = safeCollection(new URLSearchParams(search).get("returnTo"));
  const collection = explicit || safeCollection(from?.collection);
  if (collection) {
    return {
      to: collection,
      state: from?.collectionKey
        ? { collectionKey: from.collectionKey }
        : explicit
          ? { restoreCollection: true }
          : { collectionKey: undefined },
    };
  }
  return { to: fallback };
}
