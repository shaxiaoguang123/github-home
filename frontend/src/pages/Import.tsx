import {
  manifest,
  transfer,
  operationId,
  type PendingFile,
} from "../lib/intake";
import { PendingUploads } from "../components/PendingUploads";
import { ImportExecutionSection } from "../components/ImportExecutionSection";
import { ImportAnswerRecovery } from "../components/ImportAnswerRecovery";
import { FormatReview } from "../components/FormatReview";
import {
  transientFailure,
  ImportIssues,
  ImportMonitor,
  ScopeControls,
  type Scope,
} from "../components/ImportMonitor";
import { ModelSchedule } from "../components/ModelSchedule";
import { resumeModel } from "../lib/modelDispatch";
import {
  ImportProgress,
  type ImportJobProgress,
} from "../components/ImportProgress";
import { pastedFiles, readClipboardFiles } from "../components/importClipboard";
import { useRecoverableChanges } from "../components/DraftNavigation";
import { readDraft, clearDraft, writeDraft } from "../lib/privateDrafts";
import { invalidateContent } from "../lib/contentApi";
import { PageImageReview } from "../components/PageImageReview";
import {
  OcrReplayAction,
  pageRange,
  type OcrReplayState,
} from "../components/OcrReplay";
import { ImportReview } from "../components/ImportReview";
import { Fragment, useState, useRef, useEffect } from "react";
import {
  useNavigate,
  useParams,
  useSearchParams,
  Link,
} from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Upload,
  ClipboardPaste,
  FileText,
  Check,
  RotateCcw,
  X,
  ZoomIn,
  ZoomOut,
  Copy,
  Split,
  Trash2,
  ChevronUp,
  ChevronDown,
  Plus,
  Merge,
  Save,
  Scissors,
} from "lucide-react";
import { api, post, patch, refresh, download } from "../lib/api";
import { errorToast, toast } from "../lib/store";
import { dateLabel } from "../lib/hooks";
import {
  Button,
  IconButton,
  PageHead,
  Badge,
  Empty,
  Loading,
  ErrorState,
  Field,
  Modal,
  cn,
} from "../components/ui";
import { MarkdownEditor } from "../components/markdown/Editor";
import { DocumentPage, type DocumentIR } from "../components/DocumentPage";
import type { Category, PageResult } from "../lib/types";
type ImportBatch = {
  scope: Scope;
  uploads: PendingFile[];
  files: (ImportJobProgress & { id: number; filename: string })[];
  remaining_uploads: number;
  duplicates: number;
  paused_files: number;
  stopped_files: number;
  active: boolean;
  state: string;
  created: number;
  pending: number;
};

interface ImportEdits {
  signature: string;
  texts?: Record<number, string>;
  drafts?: any[];
  manual?: string;
}
function extractionLabel(method?: string) {
  if (method === "failed") return "识别失败";
  if (method === "blank-page") return "纯色页";
  if (method === "hybrid-pdf") return "原生文本 + OCR";
  if (method === "native-pdf-artwork") return "原生文本 + 图像";
  return method === "rapidocr-cpu" ? "OCR" : "原生文本";
}

export default function ImportPage() {
  const qc = useQueryClient();
  const { id } = useParams(),
    nav = useNavigate();
  const [citation, setCitation] = useSearchParams();
  const citationVersion = citation.get("version");
  const requestedCandidate = citation.get("candidate");
  const requestedOcrPage = Number(citation.get("ocrPage"));
  const [parallel, setParallel] = useState(true);
  const [tableModel, setTableModel] = useState("");
  const [formatAI, setFormatAI] = useState(true);
  const [audit, setAudit] = useState(false);
  const [semanticDuplicates, setSemanticDuplicates] = useState(true);
  const [automatic, setAutomatic] = useState(false),
    [generateMissing, setGenerateMissing] = useState(false);
  const [position, setPosition] = useState(""),
    [pasteHint, setPasteHint] = useState("");
  const registry = useQuery({
    queryKey: ["ai", "config"],
    queryFn: () => api("/ai/config"),
    enabled: !id,
  });
  const [extractChoice, pickExtract] = useState(""),
    [reviewChoice, pickReview] = useState(""),
    [answerChoice, pickAnswer] = useState("");
  const model = extractChoice || registry.data?.roles.text,
    answerModel = answerChoice || registry.data?.roles.answer,
    reviewModel = reviewChoice || registry.data?.roles.review;
  function modelPicker(
    label: string,
    value: string,
    set: (v: string) => void,
    role: string | null,
  ) {
    return (
      <label>
        {label}
        <select value={value} onChange={(e) => set(e.target.value)}>
          <option value="">
            {role
              ? "默认 · " + service(registry.data?.roles[role])
              : "关闭 · 仅发送文字"}
          </option>
          {registry.data?.models.map((m: { id: string }) => (
            <option value={m.id} key={m.id}>
              {service(m.id)}
            </option>
          ))}
        </select>
      </label>
    );
  }
  const service = (id: string) => {
    const m = registry.data?.models.find((m: { id: string }) => m.id === id);
    return m ? m.provider_id + " / " + m.model_id : "尚未绑定";
  };
  const batch = citation.get("batch");
  const batchInfo = useQuery({
    queryKey: ["import-batch", batch],
    queryFn: () => api<ImportBatch>("/v3/imports/batches/" + batch),
    enabled: !!batch && !id,
    refetchInterval: (q) => (q.state.data?.active ? 3000 : false),
  });
  const batchData = batchInfo.data;
  const batchPanel = useRef<HTMLElement>(null);
  useEffect(() => {
    if (batch && !id) batchPanel.current?.focus();
  }, [batch, id]);
  const fileRef = useRef<HTMLInputElement>(null);
  const [progress, setProgress] = useState(0),
    [uploading, setUploading] = useState(""),
    [historyPage, setHistoryPage] = useState(1),
    [drag, setDrag] = useState(false),
    [pageIndex, setPageIndex] = useState(0),
    [activeBlock, setActiveBlock] = useState(""),
    [zoom, setZoom] = useState(100),
    [texts, setTexts] = useState<Record<number, string>>({}),
    [mode, setMode] = useState("numbered"),
    [pattern, setPattern] = useState(""),
    [manual, setManual] = useState(""),
    [drafts, setDrafts] = useState<any[]>([]),
    [category, setCategory] = useState(""),
    [tags, setTags] = useState(""),
    [skip, setSkip] = useState(true),
    [busy, setBusy] = useState(false),
    [suggestedStep, suggestStep] = useState("correct"),
    [correctionPane, setCorrectionPane] = useState("text"),
    [confirm, setConfirm] = useState(false),
    [findText, setFindText] = useState(""),
    [replaceText, setReplaceText] = useState("");
  function selectStep(next: "correct" | "smart" | "preview") {
    setCitation(
      (previous) => {
        const params = new URLSearchParams(previous);
        params.set("tab", next);
        if (next !== "correct") params.delete("ocrPage");
        return params;
      },
      { replace: true },
    );
  }
  const cacheKey = "import:" + id;
  const loaded = useRef("");
  const writing = useRef(false);
  const [baseline, setBaseline] = useState<{
    texts: Record<number, string>;
    drafts: any[];
  } | null>(null);
  const [oldEdits, setOldEdits] = useState<ImportEdits | null>(null);
  const latest = useRef({ texts, drafts, manual });
  latest.current = { texts, drafts, manual };
  const changed =
    baseline && loaded.current
      ? {
          signature: loaded.current,
          ...(baseline.texts !== texts ? { texts } : {}),
          ...(baseline.drafts !== drafts ? { drafts } : {}),
          ...(manual ? { manual } : {}),
        }
      : null;
  const unsaved = !!(
    changed &&
    (changed.texts || changed.drafts || changed.manual)
  );
  useRecoverableChanges(cacheKey, unsaved ? changed : null, busy);

  const uploadLock = useRef(false),
    pauseUpload = useRef(false);
  const jobs = useQuery({
    queryKey: ["imports", historyPage],
    queryFn: () => api(`/import?limit=20&offset=${(historyPage - 1) * 20}`),
    refetchInterval: 3000,
    enabled: !id,
  });
  const job = useQuery({
    queryKey: ["import", id],
    queryFn: () => api(`/import/${id}`),
    enabled: !!id,
    refetchInterval: (query) =>
      ["queued", "processing", "importing"].includes(
        (query.state.data as any)?.status,
      ) ||
      ["queued", "running"].includes(
        (query.state.data as any)?.extraction?.status,
      ) ||
      ["queued", "running"].includes(
        (query.state.data as any)?.extraction?.audit_progress?.status,
      ) ||
      (query.state.data as any)?.extraction?.formatting > 0 ||
      (query.state.data as any)?.extraction?.waiting_answers > 0
        ? 1500
        : false,
  });
  const stageStatus = job.data?.extraction?.status;
  const reviewRevision = job.data?.extraction?.review_revision;
  useEffect(() => {
    if (reviewRevision || stageStatus === "completed")
      void qc.invalidateQueries({ queryKey: ["import-review", Number(id)] });
  }, [stageStatus, id, qc, reviewRevision]);
  const version = citationVersion || job.data?.options?.document_version;
  const ir = useQuery<DocumentIR>({
    queryKey: ["document-ir", id, version],
    queryFn: () =>
      api(`/import/${id}/ir?version=${encodeURIComponent(version)}`),
    enabled: !!id && !!version,
  });
  const cats = useQuery<PageResult<Category>>({
    queryKey: ["categories"],
    queryFn: () => api("/categories"),
  });
  useEffect(() => {
    loaded.current = "";
    setBaseline(null);
    setOldEdits(null);
    setPageIndex(0);
    setZoom(100);
    setActiveBlock("");
    setTexts({});
    setDrafts([]);
    suggestStep("correct");
    setCorrectionPane("text");
    setMode("numbered");
    setManual("");
    setCategory("");
    setTags("");
  }, [id]);
  useEffect(() => {
    if (
      !job.data ||
      !id ||
      ["queued", "processing", "importing"].includes(job.data.status)
    )
      return;
    const signature = `${id}:${job.data.options?.document_version || job.data.options?.retry_count || 0}:${job.data.status}`;
    if (loaded.current === signature) return;
    const t: Record<number, string> = {};
    job.data.pages?.forEach(
      (p: any) => (t[p.number] = p.corrected_text ?? p.text),
    );
    if (!Object.keys(t).length && job.data.corrected_text)
      t[1] = job.data.corrected_text;
    const previous = readDraft<ImportEdits>(cacheKey);
    const recovered = previous?.signature === signature ? previous : null;
    if (previous && !recovered) {
      if (writeDraft(cacheKey + ":previous", previous)) clearDraft(cacheKey);
      setOldEdits(previous);
    } else setOldEdits(readDraft(cacheKey + ":previous"));
    const savedDrafts = job.data.drafts || [];
    setBaseline({ texts: t, drafts: savedDrafts });
    setTexts(recovered?.texts ?? t);
    setDrafts(recovered?.drafts ?? savedDrafts);
    setManual(recovered?.manual || "");
    suggestStep(
      requestedCandidate &&
        job.data.status === "ready" &&
        job.data.options?.document_version
        ? "smart"
        : recovered?.drafts
          ? "preview"
          : recovered?.texts ||
              recovered?.manual ||
              savedDrafts.length ||
              job.data.status !== "ready" ||
              !job.data.options?.document_version
            ? "correct"
            : job.data.options?.automatic_request || job.data.extraction
              ? "smart"
              : "correct",
    );
    setMode(job.data.options?.split_mode || "numbered");
    setPageIndex(0);
    loaded.current = signature;
  }, [job.data, id, cacheKey, requestedCandidate]);
  const requestedPageIndex = job.data?.pages?.findIndex(
    (p: { number: number }) => p.number === requestedOcrPage,
  );
  useEffect(() => {
    if (requestedPageIndex == null || requestedPageIndex < 0) return;
    suggestStep("correct");
    setPageIndex(requestedPageIndex);
  }, [
    id,
    requestedPageIndex,
    requestedOcrPage,
    job.data?.options?.document_version,
  ]);
  const [receipt, setReceipt] = useState<{
    batch: string | null;
    added: { id: number; name: string }[];
    reused: { id: number; name: string }[];
    errors: string[];
  } | null>(null);
  async function uploadFiles(input: FileList | File[]) {
    const files = Array.from(input);
    if (uploadLock.current) {
      toast("当前文件还在上传，请稍后再试", true);
      return;
    }
    if (!files.length) return;
    setPasteHint("");
    let path = "/import";
    if (automatic) {
      if (!registry.data || !model || (generateMissing && !answerModel)) {
        toast("请先在模型服务绑定任务模型", true);
        return;
      }
      const query = new URLSearchParams({
        model,
        profile: registry.data.active_profiles[model],
        batch: operationId(),
        format_ai: String(formatAI),
        parallel: String(parallel),
      });
      let imageScope = "";
      if (formatAI && tableModel) {
        const cfg = registry.data;
        const selected = cfg.models.find(
          (m: { id: string }) => m.id === tableModel,
        );
        const provider = cfg.providers.find(
          (p: { id: string }) => p.id === selected?.provider_id,
        );
        const profile = cfg.active_profiles[tableModel];
        if (!profile || !provider?.base_url) {
          toast("请重新选择表格复核服务", true);
          return;
        }
        query.set("table_model", tableModel);
        query.set("table_profile", profile);
        imageScope =
          "本批允许将 PDF 表格裁图及对应题目、原文答案发送至 " +
          service(tableModel) +
          "（" +
          new URL(provider.base_url).host +
          "）核对，图片可能额外计费。";
      }
      if (audit) {
        const reviewer = reviewModel;
        if (!reviewer) {
          toast("请先绑定复核模型", true);
          return;
        }
        query.set("reviewer", reviewer);
        query.set("reviewer_profile", registry.data.active_profiles[reviewer]);
        if (semanticDuplicates) query.set("semantic_duplicates", "true");
      }
      if (generateMissing) {
        query.set("answer", answerModel);
        query.set("answer_profile", registry.data.active_profiles[answerModel]);
      }
      if (
        !window.confirm(
          "授权处理本批 " +
            files.length +
            " 个文件？将发送解析文本、分类、标签及其别名至 " +
            service(model) +
            "。模型服务可能按实际用量收费，本批不设累计上限。" +
            (formatAI
              ? "复杂排版与异常片段可再次发送至拆题模型审查和修复，最多两轮。"
              : "") +
            imageScope +
            (audit
              ? "原文片段与候选题另发至 " +
                service(reviewModel) +
                " 独立复核。" +
                (semanticDuplicates
                  ? "每道候选的最多 3 道相似已有题的标题和题干也会发送给复核模型。"
                  : "")
              : "") +
            (generateMissing
              ? "缺失答案的题干另发至 " +
                service(answerModel) +
                "，按题额外计费。启用格式修复时，异常生成稿可再次发给答案模型修复。"
              : "") +
            "通过检查的题目自动私有入库。",
        )
      )
        return;
      setTableModel("");
      path = "/v3/imports?" + query;
    }
    const result = {
      batch: new URLSearchParams(path.split("?")[1]).get("batch"),
      added: [] as { id: number; name: string }[],
      reused: [] as { id: number; name: string }[],
      errors: [] as string[],
    };
    setReceipt(null);
    uploadLock.current = true;
    setHistoryPage(1);
    pauseUpload.current = false;
    setUploading("校验文件内容");
    setProgress(0);
    setPosition("准备上传");
    try {
      const valid = files.filter((f) => {
        const reason = !f.size
          ? "文件为空"
          : f.size > 50 * 1024 * 1024
            ? "超过 50 MB"
            : !/\.(pdf|docx|png|jpe?g|webp|md|txt)$/i.test(f.name)
              ? "不支持此格式"
              : "";
        if (reason) result.errors.push(f.name + " · " + reason);
        return !reason;
      });
      if (!valid.length) return;
      const rows = await manifest(valid, path);
      result.batch = rows[0]?.batch ?? result.batch;
      const percentages = valid.map(() => 0),
        active = new Set<string>();
      let next = 0,
        finished = 0;
      function display() {
        setPosition("已接收 " + finished + " / " + valid.length);
        setUploading([...active].join("、") || "等待上传");
        setProgress(
          Math.floor(percentages.reduce((a, b) => a + b, 0) / valid.length),
        );
      }
      async function lane() {
        while (next < valid.length && !pauseUpload.current) {
          const index = next++,
            f = valid[index];
          active.add(f.name);
          display();
          try {
            const data = await transfer(
              f,
              rows[index],
              path,
              (n) => {
                percentages[index] = n;
                display();
              },
              () => pauseUpload.current,
            );
            if (!data) continue;
            finished++;
            (data.duplicate ? result.reused : result.added).push({
              id: data.id,
              name: f.name,
            });
            void refresh(
              "import",
              "imports",
              "import-batch",
              "dossier-imports",
              "files",
            );
          } catch (e) {
            result.errors.push(
              f.name + " · " + (e instanceof Error ? e.message : "上传失败"),
            );
          } finally {
            active.delete(f.name);
            display();
          }
        }
      }
      await Promise.all([lane(), lane()]);
    } catch (e) {
      result.errors.push(e instanceof Error ? e.message : "创建上传清单失败");
    } finally {
      uploadLock.current = false;
      setUploading("");
      void refresh("pending-uploads", "import-batch");
      setReceipt(result);
    }
  }
  const currentUpload = useRef(uploadFiles);
  currentUpload.current = uploadFiles;
  useEffect(() => {
    function paste(e: ClipboardEvent) {
      if (
        id ||
        e.defaultPrevented ||
        (e.target as HTMLElement)?.closest?.(
          "input:not([type=checkbox]):not([type=radio]),textarea,[contenteditable=true],[role=dialog]",
        )
      )
        return;
      const files = e.clipboardData ? pastedFiles(e.clipboardData) : [];
      if (files.length) {
        e.preventDefault();
        void currentUpload.current(files);
      }
    }
    window.addEventListener("paste", paste);
    return () => window.removeEventListener("paste", paste);
  }, [id]);
  async function pasteFromButton() {
    let files: File[];
    try {
      files = await readClipboardFiles();
    } catch {
      setPasteHint(
        "浏览器无法直接读取剪贴板。请在本页按 ⌘V 或 Ctrl+V，手机可用上传文件。",
      );
      return;
    }
    if (!files.length) {
      setPasteHint(
        "未读取到可上传的文件。复制电脑中的文件后，请直接按 ⌘V 或 Ctrl+V，也可以拖入文件。",
      );
      return;
    }
    await uploadFiles(files);
  }
  async function saveOnly(fn: () => Promise<void>, message: string) {
    if (writing.current) return;
    writing.current = true;
    setBusy(true);
    try {
      await fn();
      toast(message);
    } catch (e) {
      errorToast(e);
    } finally {
      writing.current = false;
      setBusy(false);
    }
  }
  async function action(name: string, body?: any) {
    if (writing.current) return;
    writing.current = true;
    setBusy(true);
    try {
      if (
        name === "retry" &&
        unsaved &&
        changed &&
        !writeDraft(cacheKey, changed)
      ) {
        throw new Error("无法保存人工校对副本，请先保存修改");
      }
      const result = await post<{ id: number }>(`/import/${id}/${name}`, body);
      await refresh("import", "imports", "dossier-imports");
      if (name === "retry" && result.id !== Number(id)) {
        nav(`/workspace/import/${result.id}`);
        toast("已打开新识别任务，原任务的校对记录仍可查看");
        return;
      }
      toast(name === "cancel" ? "任务已取消" : "任务已重新排队");
    } catch (e) {
      errorToast(e);
    } finally {
      writing.current = false;
      setBusy(false);
    }
  }
  async function saveCorrection() {
    if (!id) return;
    await patch(`/import/${id}`, {
      pages: Object.entries(texts).map(([number, corrected_text]) => ({
        number: Number(number),
        corrected_text,
      })),
      corrected_text: Object.entries(texts)
        .sort(([a], [b]) => Number(a) - Number(b))
        .map(([, text]) => text)
        .join("\n\n"),
    });
    setBaseline((b) => b && { ...b, texts });
    if (
      latest.current.texts === texts &&
      baseline?.drafts === latest.current.drafts &&
      !latest.current.manual
    )
      clearDraft(cacheKey);
    else writeDraft(cacheKey, { signature: loaded.current, ...latest.current });
    await refresh("import", "imports", "dossier-imports");
  }
  async function split() {
    if (writing.current) return;
    writing.current = true;
    setBusy(true);
    try {
      if (
        baseline &&
        baseline.drafts !== drafts &&
        !window.confirm("重新拆分会替换本机未保存的预览草稿，确定继续？")
      )
        return;
      await saveCorrection();
      if (latest.current.texts !== texts)
        throw new Error("校对文字已改变，请确认后重新拆分");
      const result = await post(`/import/${id}/split`, {
        mode,
        pattern: mode === "regex" ? pattern : undefined,
        text: mode === "manual" ? manual : undefined,
        source_page:
          mode === "manual"
            ? job.data?.pages?.[pageIndex]?.number || 1
            : undefined,
      });
      const fresh = result.drafts || result.items || [];
      setBaseline((b) => b && { ...b, drafts: fresh });
      if (latest.current.drafts === drafts) setDrafts(fresh);
      if (latest.current.manual === manual) setManual("");
      if (
        latest.current.texts === texts &&
        latest.current.drafts === drafts &&
        latest.current.manual === manual
      )
        clearDraft(cacheKey);
      selectStep("preview");
      toast("拆分结果已生成，请校对后确认入库");
    } catch (e) {
      errorToast(e);
    } finally {
      writing.current = false;
      setBusy(false);
    }
  }
  async function saveDrafts() {
    await patch(`/import/${id}/drafts`, {
      drafts: drafts.map(
        ({
          title,
          body,
          answer,
          category_id,
          tags,
          difficulty,
          source_page,
          duplicate_id,
          action,
          visibility,
          kind,
        }) => ({
          title,
          body,
          answer,
          category_id,
          tags,
          difficulty,
          source_page,
          duplicate_id,
          action,
          visibility,
          kind,
        }),
      ),
    });
    setBaseline((b) => b && { ...b, drafts });
    if (
      latest.current.drafts === drafts &&
      baseline?.texts === latest.current.texts &&
      !latest.current.manual
    )
      clearDraft(cacheKey);
    else writeDraft(cacheKey, { signature: loaded.current, ...latest.current });
    await refresh("import", "imports", "dossier-imports");
  }
  async function confirmImport() {
    if (writing.current) return;
    writing.current = true;
    setBusy(true);
    try {
      await saveDrafts();
      if (latest.current.drafts !== drafts)
        throw new Error("草稿已改变，请重新确认");
      const result = await post(`/import/${id}/confirm`, {
        category_id: category ? Number(category) : null,
        tags: tags
          .split(/[,，]/)
          .map((t) => t.trim())
          .filter(Boolean),
        skip_duplicates: skip,
        kind: mode === "note" ? "note" : "question",
      });
      toast(`已保存 ${result.result_ids?.length || 0} 条内容`);
      await invalidateContent(qc);
      setConfirm(false);
      clearDraft(cacheKey);
      setManual("");
      await refresh("import", "imports", "dossier-imports");
    } catch (e) {
      errorToast(e);
    } finally {
      writing.current = false;
      setBusy(false);
    }
  }
  function changeDraft(i: number, key: string, value: any) {
    setDrafts((d) => d.map((r, j) => (i === j ? { ...r, [key]: value } : r)));
  }
  function reorder(i: number, delta: number) {
    const a = [...drafts];
    const j = i + delta;
    if (j < 0 || j >= a.length) return;
    [a[i], a[j]] = [a[j], a[i]];
    setDrafts(a);
  }
  if (!id)
    return (
      <div className="import-center">
        <PageHead
          title="资料导入"
          actions={
            <Button asChild variant="secondary">
              <Link to="/workspace/content/question">我的题库</Link>
            </Button>
          }
        />
        <section className="v3-import-options" aria-label="处理方式">
          <div className="v3-methods">
            <button
              type="button"
              aria-pressed={automatic}
              onClick={() => setAutomatic(true)}
            >
              <strong>AI 自动整理</strong>
              <span>拆题、查重、分类并入库。只需处理存疑内容。</span>
            </button>
            <button
              type="button"
              aria-pressed={!automatic}
              onClick={() => {
                setAutomatic(false);
                setTableModel("");
              }}
            >
              <strong>本地解析</strong>
              <span>先保留原文，稍后选择智能拆题或手动校对。</span>
            </button>
          </div>
          {automatic && (
            <div className="panel">
              <div className="v3-controls">
                <h2>本批处理设置</h2>
                <Link to="/workspace/models">管理模型 →</Link>
              </div>
              {registry.isError && (
                <ErrorState
                  error={registry.error}
                  retry={() => void registry.refetch()}
                />
              )}
              <div className="form-row">
                {modelPicker("拆题模型", extractChoice, pickExtract, "text")}
              </div>
              <label>
                <input
                  type="checkbox"
                  checked={parallel}
                  onChange={(e) => setParallel(e.target.checked)}
                />{" "}
                并行处理独立分片 · 跨页内容和统一答案表保留顺序
              </label>
              <label>
                <input
                  type="checkbox"
                  checked={formatAI}
                  onChange={(e) => {
                    setFormatAI(e.target.checked);
                    setTableModel("");
                  }}
                />{" "}
                Markdown 审查与修复 ·
                复杂或异常片段可再次发送给所选模型。关闭后仅本地检查排版。
              </label>
              {formatAI && (
                <div className="form-row">
                  {modelPicker("表格裁图复核", tableModel, setTableModel, null)}
                  <small>
                    可选支持图片的模型，仅本批生效。只发送能完整归入本题的 PDF
                    表格裁图和对应文字。裁图可能包含相邻文字。
                  </small>
                </div>
              )}
              <label>
                <input
                  type="checkbox"
                  checked={audit}
                  onChange={(e) => setAudit(e.target.checked)}
                />
                独立复核 · 再检查一次题目边界和分类
              </label>
              {audit &&
                modelPicker("复核模型", reviewChoice, pickReview, "review")}
              {audit && (
                <label>
                  <input
                    type="checkbox"
                    checked={semanticDuplicates}
                    onChange={(e) => setSemanticDuplicates(e.target.checked)}
                  />
                  语义查重 · 发送相似已有题的标题和题干，由模型判断是否为不同题
                </label>
              )}
              <label>
                <input
                  type="checkbox"
                  checked={generateMissing}
                  onChange={(e) => setGenerateMissing(e.target.checked)}
                />
                只为缺失答案的题目生成参考草稿，按题另计费用
              </label>
              {generateMissing &&
                modelPicker("答案模型", answerChoice, pickAnswer, "answer")}
              <small>
                上传前会显示本批发送范围。文件上传完成后可以关闭页面，任务继续在后台运行。
              </small>
            </div>
          )}
        </section>
        <div
          className={cn("upload-zone", drag && "dragging")}
          onDragOver={(e) => {
            e.preventDefault();
            setDrag(true);
          }}
          onDragLeave={() => setDrag(false)}
          onDrop={(e) => {
            e.preventDefault();
            setDrag(false);
            void uploadFiles(e.dataTransfer.files);
          }}
        >
          <Upload size={27} strokeWidth={1.6} aria-hidden="true" />
          <div>
            <h2>{drag ? "松开即可导入" : "拖入文件，或直接粘贴"}</h2>
            <p>
              复制截图或文件后，在本页按 <kbd>⌘V</kbd> 或 <kbd>Ctrl+V</kbd>
              ，支持一次粘贴多份资料。
            </p>
            <p>PDF、DOCX、Markdown、TXT、PNG、JPEG、WebP · 每份最多 50 MB</p>
          </div>
          <input
            type="file"
            hidden
            ref={fileRef}
            aria-label="上传资料"
            multiple
            accept=".pdf,.png,.jpg,.jpeg,.webp,.md,.txt,.docx"
            onChange={(e) => {
              if (e.target.files) void uploadFiles(e.target.files);
              e.target.value = "";
            }}
          />
          <div className="intake-buttons">
            <Button
              variant="secondary"
              disabled={!!uploading}
              onClick={() => void pasteFromButton()}
            >
              <ClipboardPaste size={16} />
              粘贴
            </Button>
            <Button busy={!!uploading} onClick={() => fileRef.current?.click()}>
              <Plus size={16} />
              上传文件
            </Button>
          </div>
          {pasteHint && (
            <p role="status" style={{ gridColumn: "1/-1" }}>
              {pasteHint}
            </p>
          )}

          {uploading && (
            <div className="upload-progress">
              <p>
                {position} · {uploading} ·{" "}
                {progress === 100 ? "服务器正在接收资料" : progress + "%"}
              </p>
              <progress aria-label="上传进度" value={progress} max={100} />
              {crypto.subtle && (
                <Button
                  variant="secondary"
                  onClick={() => {
                    pauseUpload.current = true;
                    toast("当前分块接收后暂停，可稍后续传");
                  }}
                >
                  暂停上传
                </Button>
              )}
            </div>
          )}
        </div>
        {receipt && (
          <div className="intake-receipt" role="status">
            <span>
              新增 {receipt.added.length} 份 · 重复 {receipt.reused.length} 份 ·
              失败 {receipt.errors.length} 份
            </span>
            <IconButton label="关闭上传摘要" onClick={() => setReceipt(null)}>
              <X size={15} />
            </IconButton>
            {receipt.added.length === 1 && (
              <Link to={"/workspace/import/" + receipt.added[0].id}>
                查看本次导入进度 →
              </Link>
            )}
            {receipt.batch && (
              <Link
                to={
                  "/workspace/import?batch=" + encodeURIComponent(receipt.batch)
                }
              >
                查看本批进度 →
              </Link>
            )}
            {!receipt.batch && receipt.added.length > 1 && (
              <details style={{ gridColumn: "1/-1" }}>
                <summary>查看本次任务</summary>
                {receipt.added.map((f) => (
                  <p key={f.id}>
                    <Link to={"/workspace/import/" + f.id}>{f.name}</Link>
                  </p>
                ))}
              </details>
            )}
            {receipt.reused.map((f, i) => (
              <Link key={i} to={"/workspace/import/" + f.id}>
                打开原任务 · {f.name}
              </Link>
            ))}
            {receipt.errors.map((message, i) => (
              <p className="form-error" key={i}>
                {message}
              </p>
            ))}
          </div>
        )}
        {!batch && !uploading && <PendingUploads />}
        {batch && (
          <section
            className="panel import-batch"
            aria-labelledby="import-batch-title"
            tabIndex={-1}
            ref={batchPanel}
          >
            <div className="panel-head">
              <h2 id="import-batch-title">批次进度</h2>
              <Button variant="ghost" onClick={() => setCitation({})}>
                关闭批次详情
              </Button>
            </div>
            {batchInfo.isError ? (
              <ErrorState
                error={batchInfo.error}
                retry={() => void batchInfo.refetch()}
              />
            ) : !batchData ? (
              <Loading />
            ) : (
              <>
                <p role="status" className="import-batch-summary">
                  <Badge>{batchData.state}</Badge>
                  <span>{batchData.files.length} 个导入任务</span>
                  {!!batchData.uploads.length && (
                    <span>
                      已收{" "}
                      {batchData.uploads.length - batchData.remaining_uploads} /{" "}
                      {batchData.uploads.length} 份
                    </span>
                  )}
                  {!!batchData.duplicates && (
                    <span>{batchData.duplicates} 份重复</span>
                  )}
                  {!!batchData.paused_files && (
                    <span>{batchData.paused_files} 个文件暂停</span>
                  )}
                  {!!batchData.stopped_files && (
                    <span>{batchData.stopped_files} 个文件已停止</span>
                  )}
                  {!!batchData.created && (
                    <span>自动入库 {batchData.created} 题</span>
                  )}
                  {!!batchData.pending && (
                    <span>{batchData.pending} 项待核对</span>
                  )}
                </p>
                {(batchData.remaining_uploads > 0 ||
                  batchData.files.length > 0 ||
                  batchData.scope.state !== "active") && (
                  <ScopeControls scope={batchData.scope} />
                )}
                {!uploading && (
                  <PendingUploads
                    files={batchData.uploads.filter(
                      (f) => f.import_id === null,
                    )}
                  />
                )}
                <div className="import-batch-files">
                  {batchData.files.map((f) => (
                    <div key={f.id}>
                      <Link to={"/workspace/import/" + f.id}>{f.filename}</Link>
                      <ImportProgress job={f} />
                      {f.error && <p className="form-error">{f.error}</p>}
                    </div>
                  ))}
                  {batchData.uploads
                    .filter((f) => f.duplicate && f.import_id)
                    .map((f) => (
                      <div key={"duplicate-" + f.id}>
                        <Link to={"/workspace/import/" + f.import_id}>
                          打开原任务 · {f.name}
                        </Link>
                      </div>
                    ))}
                </div>
                {!!batchData.created && (
                  <div className="v3-controls">
                    <Button
                      variant="secondary"
                      onClick={() =>
                        void download(
                          "/v3/imports/batches/" + batch + "/export",
                        ).catch(errorToast)
                      }
                    >
                      导出整批 Markdown
                    </Button>
                    <Button
                      variant="secondary"
                      disabled={busy || batchData.active}
                      onClick={async () => {
                        setBusy(true);
                        try {
                          await withdrawWithPreview(
                            "/v3/imports/batches/" + batch + "/withdraw",
                          );
                        } catch (e) {
                          errorToast(e);
                        } finally {
                          setBusy(false);
                        }
                      }}
                    >
                      撤回整批
                    </Button>
                  </div>
                )}
              </>
            )}
          </section>
        )}
        <ModelSchedule />
        <ImportIssues />
        <section className="panel import-history">
          <div className="panel-head">
            <h2>导入记录</h2>
            <span className="muted">{jobs.data?.total || 0} 份资料</span>
          </div>
          {jobs.isLoading ? (
            <Loading />
          ) : jobs.isError ? (
            <ErrorState error={jobs.error} />
          ) : jobs.data?.items?.length ? (
            jobs.data.items.map((j: any) => (
              <div className="import-row" key={j.id}>
                <FileText size={24} strokeWidth={1.4} />
                <div>
                  <h3>{j.filename}</h3>
                  {j.options?.batch && (
                    <Button
                      variant="ghost"
                      size="sm"
                      onClick={() => setCitation({ batch: j.options.batch })}
                    >
                      查看本批
                    </Button>
                  )}
                  <small>
                    {dateLabel(j.created_at, true)} · {j.page_count || 0} 页
                  </small>
                  <ImportProgress job={j} />
                  {j.error && <p className="form-error">{j.error}</p>}
                </div>
                <div className="import-row-actions">
                  <Button
                    variant="secondary"
                    size="sm"
                    onClick={() => nav(`/workspace/import/${j.id}`)}
                  >
                    {j.status === "imported"
                      ? "查看结果"
                      : ["queued", "processing", "importing"].includes(
                            j.status,
                          ) ||
                          ["queued", "running"].includes(j.extraction?.status)
                        ? "查看进度"
                        : "校对与拆分"}
                  </Button>
                  {["queued", "processing"].includes(j.status) && (
                    <IconButton
                      label="取消导入"
                      onClick={async () => {
                        try {
                          await post(`/import/${j.id}/cancel`);
                          await refresh("import", "imports", "dossier-imports");
                        } catch (e) {
                          errorToast(e);
                        }
                      }}
                    >
                      <X size={15} />
                    </IconButton>
                  )}
                  {["failed", "cancelled"].includes(j.status) && (
                    <IconButton
                      label="重试导入"
                      onClick={async () => {
                        try {
                          const result = await post<{ id: number }>(
                            `/import/${j.id}/retry`,
                            {},
                          );
                          await refresh("import", "imports", "dossier-imports");
                          if (result.id !== j.id)
                            nav(`/workspace/import/${result.id}`);
                        } catch (e) {
                          errorToast(e);
                        }
                      }}
                    >
                      <RotateCcw size={15} />
                    </IconButton>
                  )}
                </div>
              </div>
            ))
          ) : (
            <Empty
              title="还没有导入资料"
              description="从一份笔记、一张截图或一份面试 PDF 开始。"
            />
          )}
          {(jobs.data?.total || 0) > 20 && (
            <div className="pagination">
              <Button
                variant="ghost"
                disabled={historyPage === 1}
                onClick={() => setHistoryPage((value) => value - 1)}
              >
                上一页
              </Button>
              <span>
                第 {historyPage} / {Math.ceil(jobs.data.total / 20)} 页
              </span>
              <Button
                variant="ghost"
                disabled={historyPage * 20 >= jobs.data.total}
                onClick={() => setHistoryPage((value) => value + 1)}
              >
                下一页
              </Button>
            </div>
          )}
        </section>
      </div>
    );
  if (job.isLoading) return <Loading />;
  if (job.isError && (!job.data || !transientFailure(job.error)))
    return <ErrorState error={job.error} />;
  if (!job.data) return <p role="status">等待连接以读取导入进度。</p>;
  const j = job.data,
    page = j.pages?.[pageIndex],
    pageNumber = page?.number || 1,
    pageImages =
      page?.blocks?.filter((block: { kind?: string }) => block.kind === "image")
        .length || 0,
    editable = ["ready", "failed", "cancelled"].includes(j.status);
  const failedPages: number[] = j.failed_pages || [];
  const retriablePages: number[] = j.retriable_failed_pages || failedPages;
  const replay: OcrReplayState | undefined = j.options?.ocr_replay;
  const replayPending = replay && !replay.job_id;
  const unassignedSources = j.extraction?.unassigned || 0;
  const pendingQuestions = Math.max(
    0,
    (j.extraction?.pending || 0) - unassignedSources,
  );
  if (citationVersion) {
    if (ir.isError) return <ErrorState error={ir.error} />;
    if (!ir.data) return <Loading />;
    const anchor = citation.get("block");
    const fromQuestion = Number(citation.get("question"));
    const selected = ir.data.blocks.find((b) => b.id === anchor);
    if (anchor && !selected) return <Empty title="此版本中没有对应文字块" />;
    const originalPage = selected?.page ?? Number(citation.get("page"));
    const sourcePage =
      ir.data.pages.find((p) => p.page === originalPage) || ir.data.pages[0];
    if (!sourcePage) return <Empty title="此版本没有可查看的原文页" />;
    return (
      <>
        <PageHead
          title={j.filename}
          description={`原文引用 · 第 ${sourcePage.page} 页`}
          actions={
            <Button asChild variant="secondary">
              {Number.isSafeInteger(fromQuestion) && fromQuestion > 0 ? (
                <Link to={`/workspace/content/question?item=${fromQuestion}`}>
                  返回题目
                </Link>
              ) : (
                <Link to={`/workspace/import/${id}`}>返回导入记录</Link>
              )}
            </Button>
          }
        />
        <section className="panel">
          {ir.data.pages.length > 1 && (
            <Field label="原始资料页码">
              <select
                value={sourcePage.page}
                onChange={(e) => {
                  const next = new URLSearchParams(citation);
                  next.delete("block");
                  next.set("page", e.target.value);
                  setCitation(next, { replace: true });
                }}
              >
                {ir.data.pages.map((p) => (
                  <option key={p.page} value={p.page}>
                    第 {p.page} 页
                  </option>
                ))}
              </select>
            </Field>
          )}
          {citationVersion === version &&
            j.ocr_replay_available &&
            !replayPending && (
              <OcrReplayAction jid={j.id} page={sourcePage.page} busy={busy} />
            )}
          <DocumentPage
            page={sourcePage}
            blocks={ir.data.blocks}
            selectedIds={anchor ? [anchor] : []}
            onSelect={(block) =>
              setCitation(
                {
                  ...Object.fromEntries(citation),
                  version: citationVersion,
                  block,
                },
                { replace: true },
              )
            }
          />
        </section>
      </>
    );
  }
  const results: {
    id: number;
    kind: string;
    title: string;
    status?: string;
  }[] = j.result_items || [];
  const questions = results.filter(
    (item) => item.kind === "question" && item.status !== "archived",
  );
  const practiceIds = questions.slice(0, 200).map((item) => item.id);
  const resultLinks = (
    <>
      {practiceIds.length > 0 && (
        <div className="sr-result-practice">
          <Button
            busy={busy}
            onClick={() =>
              void saveOnly(async () => {
                const session = await post<{ id: number }>("/practice", {
                  mode: "recall",
                  question_ids: practiceIds,
                  limit: practiceIds.length,
                });
                await qc.invalidateQueries({ queryKey: ["practice"] });
                nav("/workspace/practice?session=" + session.id);
              }, "练习已创建")
            }
          >
            练习本次导入的
            {questions.length > 200 ? "前 " : " "}
            {practiceIds.length} 道题
          </Button>
        </div>
      )}
      <div className="session-list">
        {results.map((item) => (
          <Link
            key={item.id}
            className="session-row"
            to={`/workspace/content/${item.kind}?item=${item.id}`}
          >
            <FileText size={17} aria-hidden="true" />
            <span>{item.title}</span>
          </Link>
        ))}
      </div>
    </>
  );
  const canReview = !!version && j.status === "ready";
  const requestedTab = citation.get("tab");
  const step =
    requestedTab === "preview" || requestedTab === "correct"
      ? requestedTab
      : requestedTab === "smart" && canReview
        ? "smart"
        : requestedPageIndex != null && requestedPageIndex >= 0
          ? "correct"
          : requestedCandidate && canReview
            ? "smart"
            : suggestedStep;
  return (
    <div className="import-detail">
      <PageHead
        title={j.filename}
        description={`${j.pages?.length || 0} 页资料 · 上传后可离开本页，后台会继续处理`}
        actions={
          <>
            <Button asChild variant="secondary">
              <Link to="/workspace/import">返回导入中心</Link>
            </Button>
            {j.status === "imported" && version && (
              <Button asChild variant="secondary">
                <Link
                  to={`/workspace/import/${id}?version=${encodeURIComponent(version)}`}
                >
                  查看原文
                </Link>
              </Button>
            )}
            {["queued", "processing"].includes(j.status) ? (
              <Button
                variant="secondary"
                disabled={busy}
                onClick={() => void action("cancel")}
              >
                取消任务
              </Button>
            ) : j.options?.retry_job_id ? (
              <Button asChild variant="secondary">
                <Link to={`/workspace/import/${j.options.retry_job_id}`}>
                  打开新识别任务
                </Link>
              </Button>
            ) : (
              <Button
                variant="secondary"
                disabled={busy}
                onClick={() =>
                  void action(
                    "retry",
                    retriablePages.length ? { failed_version: version } : {},
                  )
                }
              >
                <RotateCcw size={15} />
                {retriablePages.length
                  ? "重试失败页"
                  : j.retry_as_new
                    ? "新建识别任务"
                    : "重新识别"}
              </Button>
            )}
          </>
        }
      />
      <ImportExecutionSection
        key={`${j.id}:${citation.get("task")}:${citation.get("unit")}`}
        defaultOpen={
          !["ready", "imported"].includes(j.status) ||
          !!j.error ||
          failedPages.length > 0 ||
          [
            "queued",
            "running",
            "paused",
            "failed",
            "interrupted",
            "budget_exceeded",
            "cancelled",
          ].includes(j.extraction?.status) ||
          ["queued", "running", "failed", "interrupted"].includes(
            j.extraction?.audit_progress?.status,
          ) ||
          j.extraction?.formatting > 0 ||
          j.extraction?.waiting_answers > 0 ||
          !!j.extraction?.error ||
          citation.has("task")
        }
      >
        <ImportProgress job={j} />
        <ImportMonitor
          key={`${j.id}:${citation.get("task")}:${citation.get("unit")}`}
          jid={j.id}
        />
      </ImportExecutionSection>
      {!!questions.length && (
        <Button
          variant="secondary"
          onClick={() =>
            void download("/v3/imports/" + j.id + "/export").catch(errorToast)
          }
        >
          导出本文件题目
        </Button>
      )}
      <FormatReview key={"format-" + j.id} jid={j.id} />
      {j.options?.analysis_copy && (
        <p>
          这是独立校对副本。原任务的修改和入库记录已保留，确认前请核对重复题目。
        </p>
      )}
      {!!j.analysis_copies?.length && (
        <details className="panel">
          <summary>重新拆题的校对副本 · {j.analysis_copies.length}</summary>
          {j.analysis_copies.map((copy: number) => (
            <p key={copy}>
              <Link to={"/workspace/import/" + copy}>打开校对副本 #{copy}</Link>
            </p>
          ))}
        </details>
      )}
      {j.options?.retry_source_id && (
        <Link
          className="text-link"
          to={`/workspace/import/${j.options.retry_source_id}`}
        >
          查看原任务 #{j.options.retry_source_id} 的校对与入库记录
        </Link>
      )}
      {replay && (
        <section className="trace-recovery" aria-label="按页重识别与复核">
          <p>
            重识别第 {replay.reidentify.join("、")} 页 · 拆题与复核
            {pageRange(replay.first_page, replay.last_page)}
          </p>
          {replayPending && retriablePages.length > 0 && (
            <p role="status">关联页面待重试，识别完成后继续拆题。</p>
          )}
          {replayPending &&
            j.status === "ready" &&
            version !== replay.seed_version &&
            retriablePages.length === 0 && (
              <OcrReplayAction
                jid={j.id}
                page={replay.page}
                busy={busy}
                resume
              />
            )}
        </section>
      )}
      {j.error && <div className="inline-error">{j.error}</div>}
      {!!failedPages.length && (
        <p>
          {failedPages.map((number, index) => (
            <Fragment key={number}>
              {index > 0 && "、"}
              <Link
                className="text-link"
                to={`/workspace/import/${id}?ocrPage=${number}`}
              >
                第 {number} 页待重识别
              </Link>
            </Fragment>
          ))}
        </p>
      )}
      {oldEdits && (
        <details className="panel">
          <summary>有其他识别版本的本机校对记录</summary>
          <p>原文版本已经改变，请对照旧文字后再应用到当前资料。</p>
          <pre style={{ whiteSpace: "pre-wrap" }}>
            {[
              ...Object.values(oldEdits.texts || {}),
              ...(oldEdits.drafts || []).map((d) =>
                [d.title, d.body, d.answer].join("\n"),
              ),
              oldEdits.manual,
            ]
              .filter(Boolean)
              .join("\n\n")}
          </pre>
          <Button
            variant="secondary"
            onClick={() => {
              clearDraft(cacheKey + ":previous");
              setOldEdits(null);
            }}
          >
            清除旧副本
          </Button>
        </details>
      )}
      {unsaved && (
        <p role="status" className="form-hint">
          人工校对有未保存修改
        </p>
      )}
      {j.status === "ready" && results.length > 0 && (
        <details className="sr-alternative">
          <summary>本次已入库 {results.length} 条</summary>
          {resultLinks}
        </details>
      )}
      {j.extraction && (
        <section className="panel">
          {j.extraction.error && j.extraction.status !== "budget_exceeded" && (
            <p className="form-error">
              {j.extraction.error === "context_limit"
                ? "单段超出模型上下文，请缩小页码范围或改用长上下文模型"
                : j.extraction.error === "result_unknown"
                  ? "请求已发出，未能确认结果。请核对服务商记录后决定是否重发。"
                  : j.extraction.error}
            </p>
          )}
          {j.extraction.status === "budget_exceeded" && (
            <Button
              disabled={busy}
              onClick={async () => {
                if (
                  !window.confirm(
                    "取消这项旧任务的累计限制并继续？后续模型调用可能产生费用。",
                  )
                )
                  return;
                setBusy(true);
                try {
                  await post("/ai/jobs/" + j.extraction.id + "/resume_import");
                  await refresh("import", "imports", "import-task");
                } catch (e) {
                  errorToast(e);
                } finally {
                  setBusy(false);
                }
              }}
            >
              取消原限制并继续
            </Button>
          )}
          {(["queued", "running"].includes(j.extraction.status)
            ? ["pause", "cancel"]
            : ["paused", "interrupted", "failed"].includes(j.extraction.status)
              ? ["resume", "cancel"]
              : []
          ).map((action) => (
            <Button
              key={action}
              disabled={busy}
              variant="secondary"
              onClick={async () => {
                setBusy(true);
                try {
                  if (action === "resume")
                    await resumeModel(
                      j.extraction.id,
                      j.extraction.attempt,
                      j.extraction.error,
                    );
                  else await post("/ai/jobs/" + j.extraction.id + "/" + action);
                  await refresh("import", "imports", "import-task");
                } catch (e) {
                  errorToast(e);
                } finally {
                  setBusy(false);
                }
              }}
            >
              {action === "pause"
                ? "暂停"
                : action === "resume"
                  ? j.extraction.error === "result_unknown"
                    ? "确认重发"
                    : "继续处理"
                  : "取消剩余处理"}
            </Button>
          ))}
          <Link className="text-link" to="/workspace/models?studio=jobs">
            查看执行记录与用量
          </Link>
        </section>
      )}
      {!!j.extraction?.automatic && (
        <section className="panel">
          <h2>自动整理记录</h2>
          <p>
            本次自动入库 {j.extraction.automatic} 题
            {!!pendingQuestions && ` · ${pendingQuestions} 道题待复核`}
            {!!unassignedSources && ` · ${unassignedSources} 块原文未归属`}
          </p>
          {(j.extraction.completed_answers > 0 ||
            j.extraction.waiting_answers > 0) && (
            <p>
              答案草稿已生成 {j.extraction.completed_answers} 份，待完成{" "}
              {j.extraction.waiting_answers} 份。
            </p>
          )}
          {!!j.extraction.existing_answers && (
            <p>另有 {j.extraction.existing_answers} 道题已有参考答案。</p>
          )}
          <ImportAnswerRecovery
            jid={j.id}
            issues={j.extraction.answer_recovery}
            titles={Object.fromEntries(
              j.result_items.map((item: { id: number; title: string }) => [
                item.id,
                item.title,
              ]),
            )}
          />
          <details>
            <summary>分类依据与标签</summary>
            {Object.entries(
              j.extraction.decisions as Record<
                string,
                {
                  reason: string;
                  tags: string[];
                  category?: string;
                  question_id?: number;
                }
              >,
            ).map(([key, value]) => (
              <p key={key}>
                {value.question_id ? (
                  <Link to={"/workspace/questions/" + value.question_id}>
                    题目 #{value.question_id}
                  </Link>
                ) : (
                  key
                )}{" "}
                · {value.category || "原分类已变更"} · {value.reason} ·{" "}
                {value.tags.join("、")}
              </p>
            ))}
          </details>
          <Button
            variant="secondary"
            disabled={busy}
            onClick={async () => {
              setBusy(true);
              try {
                await withdrawWithPreview("/v3/imports/" + id + "/withdraw");
              } catch (e) {
                errorToast(e);
              } finally {
                setBusy(false);
              }
            }}
          >
            撤回未使用的题目
          </Button>
        </section>
      )}
      {j.status === "imported" ? (
        <section className="panel">
          <Empty
            icon={<Check size={25} />}
            title={
              failedPages.length
                ? "已保存本次确认的内容"
                : "这份资料已经整理入库"
            }
            description={`共 ${j.result_ids.length} 条内容，原始文件与导入记录已保留。`}
            action={
              <Button asChild>
                <Link
                  to={
                    j.options?.split_mode === "note"
                      ? "/workspace/content/note"
                      : "/workspace/content/question"
                  }
                >
                  {j.options?.split_mode === "note" ? "前往笔记" : "前往题库"}
                </Link>
              </Button>
            }
          />
          {resultLinks}
        </section>
      ) : ["queued", "processing", "importing"].includes(j.status) ? (
        <section className="panel">
          <p className="muted">原文处理完成后，这里会自动显示识别结果。</p>
        </section>
      ) : (
        <>
          <div className="tabs">
            {canReview && (
              <button
                className={cn("tab", step === "smart" && "active")}
                onClick={() => selectStep("smart")}
              >
                智能拆题与复核
              </button>
            )}
            <button
              className={cn("tab", step === "correct" && "active")}
              onClick={() => selectStep("correct")}
            >
              文字校对
            </button>
            <button
              className={cn("tab", step === "preview" && "active")}
              onClick={() => selectStep("preview")}
            >
              文字拆分预览 {drafts.length > 0 && <span>{drafts.length}</span>}
            </button>
          </div>
          {step === "smart" ? (
            ir.isError ? (
              <ErrorState error={ir.error} />
            ) : ir.data ? (
              <ImportReview
                key={id}
                jid={Number(id)}
                filename={j.filename}
                ir={ir.data}
                categories={cats.data?.items || []}
              />
            ) : (
              <Loading />
            )
          ) : step === "correct" ? (
            <>
              <div
                className="import-pane-switch"
                role="group"
                aria-label="校对区域"
              >
                <Button
                  variant={correctionPane === "text" ? "default" : "secondary"}
                  aria-pressed={correctionPane === "text"}
                  onClick={() => setCorrectionPane("text")}
                >
                  校对文本
                </Button>
                <Button
                  variant={
                    correctionPane === "source" ? "default" : "secondary"
                  }
                  aria-pressed={correctionPane === "source"}
                  onClick={() => setCorrectionPane("source")}
                >
                  对照原文
                </Button>
              </div>
              <div className="import-workspace">
                <section
                  className={cn(
                    "import-original",
                    correctionPane === "source" && "is-active",
                  )}
                >
                  <div className="import-preview-toolbar">
                    <select
                      aria-label="原始资料页码"
                      value={pageIndex}
                      onChange={(e) => setPageIndex(Number(e.target.value))}
                    >
                      {j.pages?.map((p: any, i: number) => (
                        <option key={p.number} value={i}>
                          第 {p.number} 页 · {extractionLabel(p.method)}
                        </option>
                      ))}
                    </select>
                    <IconButton
                      label="缩小原图"
                      onClick={() => setZoom((v) => Math.max(40, v - 20))}
                    >
                      <ZoomOut size={17} />
                    </IconButton>
                    <span>{zoom}%</span>
                    <IconButton
                      label="放大原图"
                      onClick={() => setZoom((v) => Math.min(300, v + 20))}
                    >
                      <ZoomIn size={17} />
                    </IconButton>
                  </div>
                  {ir.data?.pages[pageIndex] ? (
                    <DocumentPage
                      key={`${version}:${pageIndex}`}
                      page={ir.data.pages[pageIndex]}
                      blocks={ir.data.blocks}
                      zoom={zoom}
                      onSelect={setActiveBlock}
                    />
                  ) : (
                    <div className="import-image-scroll">
                      {page?.preview_url ? (
                        <img
                          src={page.preview_url}
                          style={{ width: zoom + "%" }}
                          alt={`原始资料第 ${page.number} 页`}
                        />
                      ) : page &&
                        j.filename.match(/\.(png|jpe?g|webp|pdf)$/i) ? (
                        <img
                          src={`/api/import/${id}/pages/${page.number}`}
                          style={{ width: zoom + "%" }}
                          alt={`原始资料第 ${page.number} 页`}
                        />
                      ) : (
                        <pre className="ocr-original-text">
                          {page?.text || j.raw_text || "此资料没有图片预览。"}
                        </pre>
                      )}
                    </div>
                  )}
                  {ir.data?.pages[pageIndex]?.preview_url && (
                    <PageImageReview
                      key={version + ":" + pageNumber}
                      jid={Number(id)}
                      version={version}
                      page={pageNumber}
                      blocks={ir.data.blocks}
                      activeBlock={activeBlock}
                      draft={{
                        key: String(pageNumber),
                        label: "附到本页校对草稿",
                        permits: () => true,
                        append: (md) =>
                          setTexts((prior) => ({
                            ...prior,
                            [pageNumber]: [prior[pageNumber], md]
                              .filter(Boolean)
                              .join("\n\n"),
                          })),
                      }}
                    />
                  )}
                  <div className="ocr-page-details">
                    {page?.method === "blank-page"
                      ? "纯色页，未调用 OCR"
                      : page?.confidence !== undefined &&
                          page?.confidence !== null
                        ? `平均置信度 ${Math.round(page.confidence * 100)}%`
                        : "原生文本提取"}{" "}
                    · {(page?.blocks?.length || 0) - pageImages} 个文字块
                    {pageImages > 0 && " · " + pageImages + " 个图像块"}
                  </div>
                  {page?.blocks?.length > 0 && (
                    <details className="ocr-page-details">
                      <summary>查看原文块位置与置信度</summary>
                      <div className="ocr-block-list">
                        {page.blocks.map((b: any, i: number) => (
                          <div key={i}>
                            <span>
                              {b.text}
                              <br />
                              <small>{JSON.stringify(b.box)}</small>
                            </span>
                            <strong>
                              {b.confidence == null
                                ? "原生文字"
                                : Math.round(b.confidence * 100) + "%"}
                            </strong>
                          </div>
                        ))}
                      </div>
                    </details>
                  )}
                </section>
                <section
                  className={cn(
                    "import-correction",
                    correctionPane === "text" && "is-active",
                  )}
                >
                  <div className="panel-head" style={{ padding: "0 0 14px" }}>
                    <h2>识别结果 · 可编辑</h2>
                    <Badge>{extractionLabel(page?.method)}</Badge>
                  </div>
                  <MarkdownEditor
                    value={texts[pageNumber] ?? j.corrected_text ?? ""}
                    onChange={(v) =>
                      setTexts((t) => ({ ...t, [pageNumber]: v }))
                    }
                    label="校对文本"
                    minHeight="350px"
                    compact
                  />
                  <div className="ocr-text-controls">
                    <Button
                      variant="secondary"
                      size="sm"
                      onClick={() => {
                        const text = texts[pageNumber] || "";
                        setTexts((t) => ({
                          ...t,
                          [pageNumber]: text.replace(
                            /([^\n])\n([^\n#\d])/g,
                            "$1 $2",
                          ),
                        }));
                      }}
                    >
                      合并断行
                    </Button>
                    <Button
                      variant="ghost"
                      size="sm"
                      onClick={() =>
                        navigator.clipboard
                          .writeText(texts[pageNumber] || "")
                          .then(() => toast("校对文本已复制"))
                          .catch(errorToast)
                      }
                    >
                      <Copy size={14} />
                      复制文本
                    </Button>
                    <Button
                      size="sm"
                      onClick={() =>
                        void saveOnly(saveCorrection, "校对结果已保存")
                      }
                    >
                      <Save size={14} />
                      保存校对
                    </Button>
                    {page && !j.options?.retry_job_id && (
                      <Button
                        variant="ghost"
                        size="sm"
                        disabled={busy}
                        onClick={() =>
                          void action("retry", { pages: [pageNumber] })
                        }
                      >
                        {j.retry_as_new
                          ? "在新任务中重新识别本页"
                          : "重新识别本页"}
                      </Button>
                    )}
                    {page && j.ocr_replay_available && !replayPending && (
                      <OcrReplayAction
                        jid={j.id}
                        page={pageNumber}
                        busy={busy}
                      />
                    )}
                  </div>
                  <div className="form-row">
                    <Field label="查找文本">
                      <input
                        value={findText}
                        onChange={(e) => setFindText(e.target.value)}
                      />
                    </Field>
                    <Field label="替换为">
                      <input
                        value={replaceText}
                        onChange={(e) => setReplaceText(e.target.value)}
                      />
                    </Field>
                    <Button
                      variant="secondary"
                      size="sm"
                      disabled={!findText}
                      onClick={() =>
                        setTexts((t) => ({
                          ...t,
                          [pageNumber]: (t[pageNumber] || "")
                            .split(findText)
                            .join(replaceText),
                        }))
                      }
                    >
                      全部替换
                    </Button>
                  </div>
                  <details className="form-hint">
                    <summary>对照原始识别结果</summary>
                    <pre className="ocr-original-text">
                      {page?.text || j.raw_text}
                    </pre>
                  </details>
                </section>
              </div>
              <section className="split-controls">
                <div className="panel-head" style={{ padding: "0 0 17px" }}>
                  <h2>整理成题目或笔记</h2>
                  <Split size={19} />
                </div>
                <div className="form-row">
                  <Field label="拆分方式">
                    <select
                      value={mode}
                      onChange={(e) => setMode(e.target.value)}
                    >
                      <option value="numbered">按编号拆分</option>
                      <option value="heading">按 Markdown 标题拆分</option>
                      <option value="qa">按问答格式拆分</option>
                      <option value="regex">自定义正则规则</option>
                      <option value="manual">手动选择文本</option>
                      <option value="note">整篇保存为笔记</option>
                    </select>
                  </Field>
                  <Button
                    busy={busy}
                    disabled={!editable}
                    onClick={() => void split()}
                  >
                    <Scissors size={15} />
                    拆分预览
                  </Button>
                </div>
                {mode === "regex" && (
                  <Field label="拆分正则表达式">
                    <input
                      value={pattern}
                      onChange={(e) => setPattern(e.target.value)}
                      placeholder="例如 (?m)^题目\s*\d+"
                    />
                  </Field>
                )}
                {mode === "manual" && (
                  <Field label="选择需要建立题目的文本">
                    <textarea
                      rows={5}
                      value={manual}
                      onChange={(e) => setManual(e.target.value)}
                    />
                  </Field>
                )}
                <p className="form-hint">
                  拆分只生成可编辑预览。检查答案、页码和分类后，再确认入库。
                </p>
              </section>
            </>
          ) : (
            <>
              <div className="panel" style={{ padding: 22 }}>
                <div className="form-row">
                  <Field label="批量分类">
                    <select
                      value={category}
                      onChange={(e) => {
                        setCategory(e.target.value);
                        setDrafts((ds) =>
                          ds.map((d) => ({
                            ...d,
                            category_id: e.target.value
                              ? Number(e.target.value)
                              : null,
                          })),
                        );
                      }}
                    >
                      <option value="">未分类</option>
                      {cats.data?.items.map((c) => (
                        <option key={c.id} value={c.id}>
                          {c.name}
                        </option>
                      ))}
                    </select>
                  </Field>
                  <Field label="批量标签">
                    <input
                      value={tags}
                      onChange={(e) => {
                        setTags(e.target.value);
                        setDrafts((ds) =>
                          ds.map((d) => ({
                            ...d,
                            tags: e.target.value
                              .split(/[,，]/)
                              .map((t) => t.trim())
                              .filter(Boolean),
                          })),
                        );
                      }}
                      placeholder="逗号分隔"
                    />
                  </Field>
                </div>
                <label className="checkbox-field">
                  <input
                    type="checkbox"
                    checked={skip}
                    onChange={(e) => setSkip(e.target.checked)}
                  />
                  跳过重复题目
                </label>
                <div className="row-actions">
                  <Button
                    variant="secondary"
                    size="sm"
                    onClick={() =>
                      setDrafts((d) => [
                        ...d,
                        {
                          title: "新的题目",
                          body: "",
                          answer: "",
                          category_id: category ? Number(category) : null,
                          tags: [],
                          difficulty: "medium",
                          source_page: 1,
                          action: "new",
                          visibility: "private",
                          kind: mode === "note" ? "note" : "question",
                        },
                      ])
                    }
                  >
                    <Plus size={14} />
                    手动添加题目
                  </Button>
                  <Button
                    variant="ghost"
                    size="sm"
                    onClick={() => void saveOnly(saveDrafts, "预览草稿已保存")}
                  >
                    保存预览草稿
                  </Button>
                </div>
              </div>
              <div className="draft-list">
                {drafts.length ? (
                  drafts.map((d, i) => (
                    <div className="draft-row" key={i}>
                      <div className="draft-row-head">
                        <span className="draft-order">{i + 1}</span>
                        <input
                          aria-label={`题目 ${i + 1} 标题`}
                          value={d.title}
                          onChange={(e) =>
                            changeDraft(i, "title", e.target.value)
                          }
                        />
                        <div className="row-actions">
                          <IconButton
                            label="上移题目"
                            disabled={i === 0}
                            onClick={() => reorder(i, -1)}
                          >
                            <ChevronUp size={16} />
                          </IconButton>
                          <IconButton
                            label="下移题目"
                            disabled={i === drafts.length - 1}
                            onClick={() => reorder(i, 1)}
                          >
                            <ChevronDown size={16} />
                          </IconButton>
                          <IconButton
                            label="合并到上一题"
                            disabled={i === 0}
                            onClick={() => {
                              const a = [...drafts];
                              a[i - 1] = {
                                ...a[i - 1],
                                body:
                                  a[i - 1].body +
                                  "\n\n" +
                                  a[i].title +
                                  "\n" +
                                  a[i].body,
                                answer: a[i - 1].answer + "\n" + a[i].answer,
                              };
                              a.splice(i, 1);
                              setDrafts(a);
                            }}
                          >
                            <Merge size={15} />
                          </IconButton>
                          <IconButton
                            label="拆分为两题"
                            onClick={() => {
                              const a = [...drafts],
                                lines = d.body.split("\n"),
                                half = Math.ceil(lines.length / 2);
                              a[i] = {
                                ...d,
                                body: lines.slice(0, half).join("\n"),
                              };
                              a.splice(i + 1, 0, {
                                ...d,
                                title: d.title + "（续）",
                                body: lines.slice(half).join("\n"),
                                answer: "",
                                duplicate_id: null,
                                action: "new",
                              });
                              setDrafts(a);
                            }}
                          >
                            <Split size={15} />
                          </IconButton>
                          <IconButton
                            label="删除预览题目"
                            onClick={() =>
                              setDrafts((ds) =>
                                ds.filter((_, index) => index !== i),
                              )
                            }
                          >
                            <Trash2 size={15} />
                          </IconButton>
                        </div>
                      </div>
                      <div className="form-row">
                        <Field label={`题目 ${i + 1} 正文`}>
                          <textarea
                            rows={4}
                            value={d.body}
                            onChange={(e) =>
                              changeDraft(i, "body", e.target.value)
                            }
                          />
                        </Field>
                        <Field label={`题目 ${i + 1} 答案`}>
                          <textarea
                            rows={4}
                            value={d.answer}
                            onChange={(e) =>
                              changeDraft(i, "answer", e.target.value)
                            }
                          />
                        </Field>
                      </div>
                      <div className="form-row">
                        <Field label="分类">
                          <select
                            value={d.category_id || ""}
                            onChange={(e) =>
                              changeDraft(
                                i,
                                "category_id",
                                Number(e.target.value) || null,
                              )
                            }
                          >
                            <option value="">未分类</option>
                            {cats.data?.items.map((c) => (
                              <option key={c.id} value={c.id}>
                                {c.name}
                              </option>
                            ))}
                          </select>
                        </Field>
                        <Field label="难度">
                          <select
                            value={d.difficulty}
                            onChange={(e) =>
                              changeDraft(i, "difficulty", e.target.value)
                            }
                          >
                            <option value="easy">基础</option>
                            <option value="medium">进阶</option>
                            <option value="hard">深入</option>
                          </select>
                        </Field>
                        <Field label="公开权限">
                          <select
                            value={d.visibility || "private"}
                            onChange={(e) =>
                              changeDraft(i, "visibility", e.target.value)
                            }
                          >
                            <option value="private">私有</option>
                            <option value="public">
                              公开草稿（需另行发布）
                            </option>
                          </select>
                        </Field>
                        <Field label="来源页码">
                          <input
                            type="number"
                            min="1"
                            value={d.source_page}
                            onChange={(e) =>
                              changeDraft(
                                i,
                                "source_page",
                                Number(e.target.value),
                              )
                            }
                          />
                        </Field>
                        <Field label="处理方式">
                          <select
                            value={d.action}
                            onChange={(e) =>
                              changeDraft(i, "action", e.target.value)
                            }
                          >
                            <option value="new">新建内容</option>
                            <option value="skip">跳过</option>
                            {d.duplicate_id && (
                              <option value="update">
                                更新重复内容（公开版请另建草稿）
                              </option>
                            )}
                          </select>
                        </Field>
                      </div>
                      <Field label={`题目 ${i + 1} 标签`}>
                        <input
                          value={(d.tags || []).join(", ")}
                          onChange={(e) =>
                            changeDraft(
                              i,
                              "tags",
                              e.target.value
                                .split(/[,，]/)
                                .map((t) => t.trim())
                                .filter(Boolean),
                            )
                          }
                        />
                      </Field>
                      <div className="draft-row-foot">
                        <Badge>
                          {d.kind === "note" ? "Markdown 笔记" : "八股题目"}
                        </Badge>
                        <Badge>
                          {d.visibility === "public"
                            ? "公开草稿（需另行发布）"
                            : "私有"}
                        </Badge>
                        {d.duplicate_id && (
                          <Badge tone="amber">重复内容 #{d.duplicate_id}</Badge>
                        )}
                        <span>{d.tags?.join(" · ")}</span>
                      </div>
                    </div>
                  ))
                ) : (
                  <Empty
                    title="还没有文字拆分草稿"
                    description={
                      canReview
                        ? "从文字校对拆分的草稿会显示在这里。智能拆题和原文分配的草稿在复核队列。"
                        : "可从文字校对拆分题目，或在此手动添加题目。"
                    }
                    action={
                      canReview && (
                        <Button
                          variant="secondary"
                          onClick={() => selectStep("smart")}
                        >
                          前往复核队列
                        </Button>
                      )
                    }
                  />
                )}
              </div>
              {drafts.length > 0 && (
                <div className="import-confirm-bar">
                  <div>
                    <strong>
                      {drafts.filter((d) => d.action !== "skip").length}{" "}
                      条内容准备入库
                    </strong>
                    <p>确认后保存到数据库，保留原始资料与来源页码。</p>
                  </div>
                  <Button
                    busy={busy}
                    disabled={drafts.some((d) => !d.title.trim())}
                    onClick={() => setConfirm(true)}
                  >
                    <Check size={16} />
                    确认入库
                  </Button>
                </div>
              )}
            </>
          )}
        </>
      )}
      <Modal
        open={confirm}
        onOpenChange={setConfirm}
        title="确认导入这些内容？"
        description={`将保存 ${drafts.filter((d) => d.action !== "skip").length} 条内容，默认私有。相同任务重复确认不会重复写入。`}
      >
        <div className="modal-actions">
          <Button variant="secondary" onClick={() => setConfirm(false)}>
            继续检查
          </Button>
          <Button busy={busy} onClick={() => void confirmImport()}>
            确认保存到知识库
          </Button>
        </div>
      </Modal>
    </div>
  );
}

async function withdrawWithPreview(path: string) {
  const preview = await post<{
    removed: number;
    protected: number;
    expected: string;
  }>(path + "?preview=true");
  if (
    !window.confirm(
      `将 ${preview.removed} 道题移至回收站，保留 ${preview.protected} 道受保护的题目。原文、分类和标签会保留。确认撤回？`,
    )
  )
    return;
  await post(path + "?expected=" + preview.expected);
  toast(
    "移至回收站 " + preview.removed + " 题，保护 " + preview.protected + " 题",
  );
  await refresh();
}
