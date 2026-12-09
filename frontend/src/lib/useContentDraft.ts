import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
} from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import {
  invalidateContent,
  createEditorContent,
  patchEditorContent,
  type ContentInput,
} from "./contentApi";
import { collectionBack, withReturnTo } from "./collectionRoute";
import { api, ApiError } from "./api";
import { useDraftGuard } from "../components/DraftNavigation";
import {
  activeDraftSession,
  clearDraft,
  readDraft,
  writeDraft,
} from "./privateDrafts";
import { errorToast, toast } from "./store";
import type { Content } from "./types";

type EditorDraft = Record<string, any>;
type Recovery = {
  draft: EditorDraft;
  draftId: string;
  first?: EditorDraft;
  conflict?: boolean;
};
export function useContentDraft(
  id: string | undefined,
  defaults: Required<ContentInput>,
  server?: Content,
) {
  const key = id ? "content:" + id : "new:" + defaults.kind;
  const [initial] = useState(() => readDraft<Recovery>(key));
  const [draft, renderDraft] = useState<EditorDraft>(
    initial?.draft || server || defaults,
  );
  const [dirty, setDirty] = useState(!!initial),
    [busy, setBusy] = useState(false),
    [conflict, setConflict] = useState(!!initial?.conflict);
  const [failed, setFailed] = useState(false),
    [savedAt, setSavedAt] = useState("");
  const [draftId] = useState(() => initial?.draftId || crypto.randomUUID());
  const state = useRef({
    draft,
    dirty,
    conflict,
    draftId,
    first: initial?.first,
  });
  const loaded = useRef(!!initial || !!server),
    mounted = useRef(true),
    session = useRef(activeDraftSession());
  const location = useLocation();
  const saving = useRef(false),
    nav = useNavigate(),
    qc = useQueryClient();
  useLayoutEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);
  const stillHere = () =>
    mounted.current && session.current === activeDraftSession();
  function apply(value: EditorDraft, modified: boolean) {
    state.current.draft = value;
    state.current.dirty = modified;
    renderDraft(value);
    setDirty(modified);
  }
  const keep = useCallback(() => {
    if (session.current !== activeDraftSession()) return false;
    const { draft, first, draftId, conflict } = state.current;
    return writeDraft(key, { draft, first, draftId, conflict });
  }, [key]);
  const adopt = useCallback(
    (value: EditorDraft) => {
      state.current.conflict = false;
      state.current.first = undefined;
      setConflict(false);
      setFailed(false);
      clearDraft(key);
      apply(value, false);
    },
    [key],
  );
  useEffect(() => {
    if (!id || !server) return;
    if (
      !loaded.current ||
      (!state.current.dirty && server.version > state.current.draft.version)
    ) {
      loaded.current = true;
      adopt(server);
    } else if (
      state.current.dirty &&
      server.version > state.current.draft.version
    ) {
      state.current.conflict = true;
      setConflict(true);
    }
  }, [id, server, adopt]);
  useEffect(() => {
    if (!dirty) return;
    const flush = () => {
      if (state.current.dirty) keep();
    };
    const timer = window.setTimeout(flush, 300);
    window.addEventListener("pagehide", flush);
    return () => {
      window.clearTimeout(timer);
      window.removeEventListener("pagehide", flush);
    };
  }, [draft, dirty, conflict, keep]);
  function change(field: string, value: unknown) {
    apply({ ...state.current.draft, [field]: value }, true);
  }
  async function save(auto = false, stay = false) {
    if (
      saving.current ||
      state.current.conflict ||
      !state.current.draft.title.trim()
    )
      return;
    saving.current = true;
    setBusy(true);
    setFailed(false);
    try {
      let data: Content;
      // Mutations are serialized. A response acknowledges only its input snapshot.
      do {
        const latest = state.current.draft;
        if (!latest.title.trim()) return;
        const target = latest.id || id;
        const snapshot = target ? latest : state.current.first || latest;
        const payload = Object.fromEntries(
          Object.keys(defaults).map((k) => [k, snapshot[k]]),
        ) as ContentInput;
        if (target) {
          const { kind: _kind, ...fields } = payload;
          data = await patchEditorContent(target, {
            ...fields,
            version: snapshot.version,
          });
        } else {
          state.current.first = snapshot;
          keep();
          data = await createEditorContent(payload, state.current.draftId);
        }
        if (!stillHere()) return;
        const changed = Object.keys(defaults).some(
          (k) =>
            JSON.stringify(state.current.draft[k]) !==
            JSON.stringify(snapshot[k]),
        );
        state.current.first = undefined;
        apply(
          changed
            ? { ...state.current.draft, id: data.id, version: data.version }
            : data,
          changed,
        );
        if (changed) keep();
      } while (state.current.dirty);
      clearDraft(key);
      qc.setQueryData(["content-detail", String(data.id)], data);
      void invalidateContent(qc);
      setSavedAt(
        new Date().toLocaleTimeString("zh-CN", {
          hour: "2-digit",
          minute: "2-digit",
        }),
      );
      if (!auto) toast("内容已保存");
      if (!id && !stay)
        nav(
          withReturnTo(
            "/workspace/editor/" + data.id,
            collectionBack(
              location.state,
              "/workspace/content/" + data.kind,
              location.search,
            ).to,
          ),
          {
            replace: true,
            state: location.state,
          },
        );
      return data;
    } catch (e) {
      if (stillHere()) {
        if (e instanceof ApiError && e.status === 409) {
          if (e.detail?.content_id)
            apply({ ...state.current.draft, id: e.detail.content_id }, true);
          state.current.conflict = true;
          setConflict(true);
        } else {
          if (
            state.current.first &&
            e instanceof ApiError &&
            [400, 404, 413, 422].includes(e.status)
          ) {
            // This request was rejected before insertion. The next create may
            // use the corrected fields. Uncertain network failures keep the receipt.
            state.current.first = undefined;
          }
          setFailed(true);
        }
        keep();
        errorToast(e);
      }
    } finally {
      saving.current = false;
      if (stillHere()) setBusy(false);
    }
  }
  const saveRef = useRef(save);
  saveRef.current = save;
  useEffect(() => {
    if (!id || !dirty || !draft.title.trim() || conflict || failed || busy)
      return;
    const timer = window.setTimeout(() => void saveRef.current(true), 2500);
    return () => window.clearTimeout(timer);
  }, [draft, dirty, id, conflict, failed, busy]);
  // Register live state so the canonical URL replacement after a save never asks to discard an acknowledged write.
  useDraftGuard({
    dirty,
    isDirty: () => state.current.dirty,
    busy,
    keep,
    discard: () => {
      clearDraft(key);
      state.current.dirty = false;
    },
    save: async () => !!(await save(false, true)),
  });
  async function reloadServer() {
    const target = state.current.draft.id || id;
    if (!target) return;
    try {
      const data = await api<Content>("/content/" + target);
      if (!stillHere()) return;
      adopt(data);
      qc.setQueryData(["content-detail", String(target)], data);
      if (!id)
        nav(
          withReturnTo(
            "/workspace/editor/" + target,
            collectionBack(
              location.state,
              "/workspace/content/" + defaults.kind,
              location.search,
            ).to,
          ),
          {
            replace: true,
            state: location.state,
          },
        );
    } catch (e) {
      errorToast(e);
    }
  }
  function privateCopy() {
    // A copy requires its own create receipt and must be reviewed before publication.
    const copyId = crypto.randomUUID();
    const copy: EditorDraft = {
      ...state.current.draft,
      id: undefined,
      version: undefined,
      visibility: "private",
      status: "draft",
    };
    const dest = "new:" + copy.kind;
    if (id && readDraft(dest)) {
      toast("已有此类型的本机新草稿，请先处理后再另存", true);
      return;
    }
    if (!writeDraft(dest, { draft: copy, draftId: copyId })) {
      toast("本机无法保留副本，请先复制正文", true);
      return;
    }
    if (id) {
      clearDraft(key);
      state.current.dirty = false;
      nav(
        withReturnTo(
          "/workspace/new/" + copy.kind,
          collectionBack(
            location.state,
            "/workspace/content/" + copy.kind,
            location.search,
          ).to,
        ),
        { state: location.state },
      );
    } else {
      state.current.draftId = copyId;
      state.current.first = undefined;
      state.current.conflict = false;
      setConflict(false);
      setFailed(false);
      apply(copy, true);
    }
  }
  return {
    draft,
    dirty,
    busy,
    conflict,
    failed,
    savedAt,
    change,
    save,
    adopt,
    privateCopy,
    reloadServer,
    extra: (field: string, value: unknown) =>
      change("extra", { ...state.current.draft.extra, [field]: value }),
  };
}
