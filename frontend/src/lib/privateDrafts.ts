// Authenticated tab recovery. The scope is an opaque non-credential tag issued with /auth/me.
const prefix = "margin:draft:";
const searchPrefix = "margin-search-private";
const logoutKey = "margin:drafts-revoked";
const memory = new Map<string, { expires: number; value: unknown }>();
let scope = "";
const lifetime = 8 * 60 * 60 * 1000;

function getStorage() {
  try {
    return window.sessionStorage;
  } catch {
    return null;
  }
}
function dropWhere(keep: (key: string) => boolean) {
  const storage = getStorage();
  for (const key of [...memory.keys()]) if (!keep(key)) memory.delete(key);
  if (storage)
    for (const key of Object.keys(storage)) {
      if (
        (key.startsWith(prefix) || key.startsWith(searchPrefix)) &&
        !keep(key)
      )
        storage.removeItem(key);
    }
}
export function beginDraftSession(next: string) {
  if (!next || next === scope) return;
  scope = next;
  dropWhere(
    (key) => key.startsWith(prefix + next + ":") || key === privateSearchKey(),
  );
  const storage = getStorage();
  if (storage)
    for (const key of Object.keys(storage)) {
      if (!key.startsWith(prefix)) continue;
      try {
        if (JSON.parse(storage.getItem(key)!).expires > Date.now()) continue;
      } catch {
        /* Remove incomplete recovery records. */
      }
      storage.removeItem(key);
    }
}
export function endDraftSession(broadcast = true) {
  const previous = scope;
  scope = "";
  dropWhere(() => false);
  if (broadcast && previous) {
    try {
      localStorage.setItem(logoutKey, previous);
    } catch {
      /* Other tabs revalidate on focus. */
    }
  }
}
window.addEventListener("storage", (e) => {
  if (e.key === logoutKey && e.newValue && e.newValue === scope) {
    endDraftSession(false);
    window.dispatchEvent(new Event("margin:session-ended"));
  }
});
export const activeDraftSession = () => scope;
export const privateSearchKey = () =>
  scope ? searchPrefix + ":" + scope : searchPrefix;
export function hasPrivateDrafts() {
  return (
    !!scope &&
    (memory.size > 0 ||
      Object.keys(getStorage() || {}).some((k) =>
        k.startsWith(prefix + scope + ":"),
      ))
  );
}
export function readDraft<T>(name: string): T | null {
  if (!scope) return null;
  const key = prefix + scope + ":" + name;
  const cached = memory.get(key);
  if (cached && cached.expires > Date.now()) return cached.value as T;
  memory.delete(key);
  try {
    const record = JSON.parse(getStorage()?.getItem(key) || "null");
    if (record && record.expires > Date.now()) return record.value;
  } catch {
    /* A corrupt or expired record is never restored. */
  }
  getStorage()?.removeItem(key);
  return null;
}
export function writeDraft<T>(name: string, value: T): boolean {
  if (!scope) return false;
  const key = prefix + scope + ":" + name;
  const record = { expires: Date.now() + lifetime, value };
  memory.set(key, record);
  try {
    const storage = getStorage();
    if (!storage) return false;
    storage.setItem(key, JSON.stringify(record));
    return true;
  } catch {
    return false;
  }
}
export function clearDraft(name: string) {
  const key = prefix + scope + ":" + name;
  memory.delete(key);
  getStorage()?.removeItem(key);
}
