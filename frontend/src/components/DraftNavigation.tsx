import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  useSyncExternalStore,
} from "react";
import { useBlocker } from "react-router-dom";
import {
  activeDraftSession,
  writeDraft,
  clearDraft,
} from "../lib/privateDrafts";
import { Button, Modal } from "./ui";

interface Guard {
  dirty: boolean;
  isDirty?: () => boolean;
  busy?: boolean;
  keep: () => boolean;
  discard: () => void;
  save?: () => Promise<boolean>;
}
const guards = new Set<{ current: Guard }>();
const listeners = new Set<() => void>();
const subscribe = (fn: () => void) => {
  listeners.add(fn);
  return () => {
    listeners.delete(fn);
  };
};
const pending = () =>
  [...guards]
    .map((g) => g.current)
    .filter((g) => (g.isDirty ? g.isDirty() : g.dirty));
export const hasUnsavedInputs = () => pending().length > 0;
const saving = () => pending().some((g) => g.busy);

function isImportTabChange(
  current: { pathname: string; search: string },
  next: { pathname: string; search: string },
) {
  if (
    current.pathname !== next.pathname ||
    !/^\/workspace\/import\/\d+$/.test(current.pathname)
  )
    return false;
  const before = new URLSearchParams(current.search);
  const after = new URLSearchParams(next.search);
  const tabs = after.getAll("tab");
  if (tabs.length !== 1 || !["correct", "smart", "preview"].includes(tabs[0]))
    return false;
  before.delete("tab");
  after.delete("tab");
  if (tabs[0] !== "correct" && !after.has("ocrPage")) before.delete("ocrPage");
  before.sort();
  after.sort();
  return before.toString() === after.toString();
}

export function useDraftGuard(guard: Guard) {
  const ref = useRef(guard);
  ref.current = guard;
  useLayoutEffect(() => {
    guards.add(ref);
    return () => {
      guards.delete(ref);
      listeners.forEach((fn) => fn());
    };
  }, []);
  useLayoutEffect(() => {
    listeners.forEach((fn) => fn());
  }, [guard.busy, guard.dirty]);
}
export function DraftNavigation() {
  const blocker = useBlocker(({ currentLocation, nextLocation }) => {
    const dirty = pending();
    if (!activeDraftSession() || !dirty.length) return false;
    if (
      currentLocation.pathname === nextLocation.pathname &&
      (currentLocation.pathname === "/workspace/settings" ||
        currentLocation.search === nextLocation.search)
    )
      return false;
    if (isImportTabChange(currentLocation, nextLocation)) {
      try {
        // Tab content may unmount; persist every editor before allowing it.
        if (dirty.every((guard) => guard.keep())) return false;
      } catch {
        // A failed recovery write still uses the normal leave confirmation.
      }
    }
    return true;
  });
  const [working, setWorking] = useState(false);
  const busy = useSyncExternalStore(subscribe, saving);
  const [message, setMessage] = useState("");
  useEffect(() => {
    function guardUnload(e: BeforeUnloadEvent) {
      if (pending().length && activeDraftSession()) {
        pending().forEach((g) => g.keep());
        e.preventDefault();
        e.returnValue = "";
      }
    }
    window.addEventListener("beforeunload", guardUnload);
    return () => window.removeEventListener("beforeunload", guardUnload);
  }, []);
  if (blocker.state !== "blocked") return null;
  const stay = () => {
    setMessage("");
    blocker.reset();
  };
  return (
    <Modal
      open
      onOpenChange={(open) => {
        if (!open && !working) stay();
      }}
      title="离开编辑页面？"
      description="此标签页有尚未保存的修改。保留的草稿可在本次登录中恢复，最长 8 小时。"
    >
      {message && <p role="alert">{message}</p>}
      <div className="modal-actions" style={{ flexWrap: "wrap" }}>
        <Button variant="secondary" disabled={working} onClick={stay}>
          继续编辑
        </Button>
        <Button
          variant="secondary"
          disabled={busy || working}
          onClick={() => {
            if (pending().some((g) => !g.keep())) {
              setMessage(
                "浏览器无法保存恢复副本。请继续编辑并保存，或选择放弃更改。",
              );
              return;
            }
            setMessage("");
            blocker.proceed();
          }}
        >
          保留草稿并离开
        </Button>
        <Button
          variant="ghost"
          disabled={busy || working}
          onClick={() => {
            pending().forEach((g) => g.discard());
            setMessage("");
            blocker.proceed();
          }}
        >
          放弃更改
        </Button>
        {pending().length > 0 && pending().every((g) => g.save) && (
          <Button
            busy={working}
            disabled={busy}
            onClick={async () => {
              setWorking(true);
              try {
                for (const g of pending())
                  if (!(await g.save!())) {
                    setMessage("未能保存全部修改，请返回编辑页面处理。");
                    return;
                  }
                setMessage("");
                blocker.proceed();
              } catch (e) {
                setMessage(
                  e instanceof Error ? e.message : "保存失败，请重试。",
                );
              } finally {
                setWorking(false);
              }
            }}
          >
            保存后离开
          </Button>
        )}
      </div>
    </Modal>
  );
}

// Debounce browser storage writes; flush before unload or an in-app tab unmount.
export function useRecoverableChanges<T>(
  key: string,
  value: T | null,
  busy: boolean,
  save?: () => Promise<boolean>,
  discard?: () => void,
) {
  const session = useRef(activeDraftSession());
  const current = useRef(value);
  current.current = value;
  const discarded = useRef(false);
  const persist = useCallback(
    () =>
      discarded.current ||
      current.current === null ||
      (session.current === activeDraftSession() &&
        writeDraft(key, current.current)),
    [key],
  );
  useEffect(() => {
    if (value === null) return;
    const timer = window.setTimeout(persist, 300);
    return () => window.clearTimeout(timer);
  }, [persist, value]);
  useLayoutEffect(() => {
    const onHide = () => {
      persist();
    };
    window.addEventListener("pagehide", onHide);
    return () => {
      onHide();
      window.removeEventListener("pagehide", onHide);
    };
  }, [persist]);
  useDraftGuard({
    dirty: value !== null,
    busy,
    keep: persist,
    save,
    discard: () => {
      discarded.current = true;
      current.current = null;
      clearDraft(key);
      discard?.();
    },
  });
}
