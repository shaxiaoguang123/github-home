import { useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { DocumentPage, type DocumentIR } from "./DocumentPage";
import { api, post, refresh, upload } from "../lib/api";
import { errorToast, toast } from "../lib/store";
import { Button, ErrorState, Loading, Modal } from "./ui";
import { Markdown } from "./markdown/Deferred";
import { changedLines } from "./RevisionChanges";
import { PublishedFormatCheck } from "./PublishedFormatCheck";
import "./ImportMonitor.css";
type Pair = { stem: string; answer: string };
type Row = {
  generated: boolean;
  id: number;
  title: string;
  state: string;
  actor: string;
  question_id: number | null;
  pages: number[];
  issues: { field: string; code: string; line: number }[];
};
type Detail = Row & {
  reason?: string;
  source: Pair & {
    question_blocks: string[];
    answer_blocks: string[];
    scan_spaces?: number;
  };
  draft: Pair;
  history: number[];
  version: string;
  expected_revision: number | null;
  current: number | null;
  rules: string;
};
type List = {
  items: Row[];
  total: number;
  counts: { passed: number; waiting: number; review: number };
};
const labels: Record<string, string> = {
  all: "全部",
  passed: "已通过",
  waiting: "模型处理中",
  review: "需核对",
  owner: "人工",
  model: "模型",
  local: "本地",
  unsupported_layout: "原文含复杂表格或无法还原的图片",
  table_header: "表格缺少分隔行",
  open_fence: "代码围栏未闭合",
  source_truncated: "原始代码可能截断",
  unfenced_code: "疑似代码缺少围栏",
  indent_evidence: "需要核对缩进",
  math_boundary: "公式边界不完整",
  math_render: "公式无法渲染",
  table_width: "表格列数不一致",
  requested_review: "单题复查完成，请对照后采用",
  manual_difference: "需人工核对内容变化",
  raw_html: "原始 HTML 需转义或置于代码块",
  image_source: "图片引用需要站内附件",
  unsafe_link: "不安全链接",
  diagram_review: "请核对图表",
  render_unavailable: "本地渲染器不可用",
  empty_render: "内容未能显示",
  render_error: "无法渲染",
  too_large: "片段过长",
};
const visible = (v: string) => v.replaceAll(" ", "·").replaceAll("\t", "→   ");
const imageReference =
  /^(?:<img(?=[\s/>])[^<>\r\n]*>|!\[([^\]\r\n]*)\]\([^\r\n()]*\))$/i;
function Evidence({
  jid,
  version,
  ids,
}: {
  jid: number;
  version: string;
  ids: string[];
}) {
  const [open, toggle] = useState(false),
    [page, pick] = useState(0),
    [selected, choose] = useState("");
  const q = useQuery({
    queryKey: ["format-source", jid, version],
    queryFn: () =>
      api<DocumentIR>(
        "/import/" + jid + "/ir?version=" + encodeURIComponent(version),
      ),
    enabled: open,
    staleTime: Infinity,
  });
  const wanted = new Set(ids),
    blocks = q.data?.blocks.filter((b) => wanted.has(b.id)) || [],
    numbers = new Set(blocks.map((b) => b.page)),
    pages = q.data?.pages.filter((p) => numbers.has(p.page)) || [],
    current = pages[page];
  return (
    <div>
      <Button
        variant="ghost"
        aria-expanded={open}
        onClick={() => toggle(!open)}
      >
        {open ? "收起原页" : "展开原页与定位"}
      </Button>
      {open &&
        (q.isError ? (
          <ErrorState error={q.error} />
        ) : !q.data ? (
          <Loading />
        ) : current ? (
          <>
            {pages.length > 1 && (
              <select
                aria-label="来源页"
                value={page}
                onChange={(e) => {
                  pick(+e.target.value);
                  choose("");
                }}
              >
                {pages.map((p, i) => (
                  <option key={p.page} value={i}>
                    第 {p.page} 页
                  </option>
                ))}
              </select>
            )}
            <DocumentPage
              page={current}
              blocks={blocks}
              selectedIds={selected ? [selected] : ids}
              onSelect={choose}
            />
          </>
        ) : (
          <p>此版本没有可定位的原页。</p>
        ))}
    </div>
  );
}
function Check({
  jid,
  initial: snapshot,
  dirty,
  select,
}: {
  jid: number;
  initial: Detail;
  dirty: (value: boolean) => void;
  select: (id: number) => void;
}) {
  const [initial] = useState(snapshot);
  const editor = useRef<HTMLTextAreaElement>(null);
  const [checks, setChecks] = useState<{
    draft: Pair;
    issues: Detail["issues"];
  } | null>(null);
  const path = "/v3/imports/" + jid + "/format/" + initial.id;
  function locate(issue: Detail["issues"][number]) {
    const target =
      issue.field === "answer"
        ? "answer"
        : issue.field === "stem"
          ? "stem"
          : field;
    setField(target);
    setMode("源码");
    requestAnimationFrame(() => {
      const el = editor.current;
      if (!el) return;
      const lines = draft[target].split("\n"),
        n = Math.min(lines.length, Math.max(1, issue.line)) - 1;
      const start = lines
        .slice(0, n)
        .reduce((sum, line) => sum + line.length + 1, 0);
      el.focus();
      el.setSelectionRange(start, start + lines[n].length);
      el.scrollTop = Math.max(
        0,
        (n - 2) * (parseFloat(getComputedStyle(el).lineHeight) || 22),
      );
    });
  }
  async function recheck(target: "local" | "all" | keyof Pair) {
    setBusy(true);
    try {
      if (target === "local") {
        setChecks({
          draft,
          ...(await post<{ issues: Detail["issues"] }>(path + "/check", draft)),
        });
        return;
      }
      const cfg = await api<{
        roles: { text?: string };
        models: { id: string; provider_id: string; model_id: string }[];
        providers: { id: string; base_url: string }[];
        active_profiles: Record<string, string>;
      }>("/ai/config");
      const m = cfg.models.find((m) => m.id === cfg.roles.text),
        provider = cfg.providers.find((p) => p.id === m?.provider_id);
      if (!m || !provider) throw new Error("请先绑定默认文本模型");
      const scope =
        target === "all"
          ? "题干、来源答案"
          : target === "stem"
            ? "题干"
            : "来源答案";
      if (
        !confirm(
          `发送本题已保存的题名、${scope}和对应检查结果至 ${provider.base_url} / ${m.model_id}。可能产生费用，结果需手动核对。继续？`,
        )
      )
        return;
      await post(path + "/recheck", {
        expected_revision: initial.expected_revision,
        profile: cfg.active_profiles[m.id],
        field: target === "all" ? undefined : target,
      });
      select(0);
      toast("已提交单题复查");
      await refresh("format", "monitor", "import", "import-review");
    } catch (e) {
      errorToast(e);
    } finally {
      setBusy(false);
    }
  }
  const [field, setField] = useState<keyof Pair>(
      initial.generated ? "answer" : "stem",
    ),
    [mode, setMode] = useState("预览"),
    [draft, setDraft] = useState(initial.draft),
    [busy, setBusy] = useState(false);
  const source = initial.source[field],
    value = draft[field],
    delta = changedLines(source, value);
  const editable = !!initial.current;
  const issues = checks?.draft === draft ? checks.issues : initial.issues;
  const block = (
    field === "stem"
      ? initial.source.question_blocks
      : initial.source.answer_blocks
  )[0];
  async function addImage(file: File) {
    const start = editor.current?.selectionStart ?? 0;
    const end = editor.current?.selectionEnd ?? start;
    const selected = value.slice(start, end);
    const reference = selected.trim();
    const match = imageReference.exec(reference);
    if (reference && !match) {
      toast("请完整选中一处图片引用，或取消选择后追加图片。", true);
      return;
    }
    setBusy(true);
    try {
      const image = await upload(file);
      if (!["image/png", "image/jpeg", "image/webp"].includes(image.mime_type))
        throw new Error("请选择 PNG、JPEG 或 WebP 图片");
      const markdown = `![${match?.[1] || "图片"}](/api/files/${image.id}/download)`;
      dirty(true);
      setDraft((old) => ({
        ...old,
        [field]: match
          ? value.slice(0, start) +
            selected.replace(reference, () => markdown) +
            value.slice(end)
          : value + "\n\n" + markdown + "\n",
      }));
      toast(match ? "图片引用已替换" : "图片已追加");
    } catch (error) {
      errorToast(error);
    } finally {
      setBusy(false);
    }
  }
  async function adopt() {
    if (
      !confirm(
        initial.generated
          ? "核对完成并另存为 AI 参考草稿？"
          : "已对照原文？将保存为新整理版本，仍需在校对区确认入库。",
      )
    )
      return;
    setBusy(true);
    try {
      const r = await post<{ id: number }>(
        "/v3/imports/" + jid + "/format/" + initial.id + "/adopt",
        {
          ...draft,
          expected_revision: initial.expected_revision,
          current: initial.current,
          acknowledge: true,
        },
      );
      await refresh("format", "import", "imports", "import-review", "monitor");
      toast("已保存整理稿，旧版本已保留");
      select(r.id);
    } catch (e) {
      errorToast(e);
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="format-check">
      <h3>{initial.title}</h3>
      <div className="v3-controls">
        <label>
          整理版本{" "}
          <select
            value={initial.id}
            onChange={(e) => {
              if (
                draft === initial.draft ||
                confirm("放弃未保存的编辑并切换版本？")
              )
                select(+e.target.value);
            }}
          >
            {initial.history.map((id) => (
              <option key={id} value={id}>
                #{id}
              </option>
            ))}
          </select>
        </label>
        <small>
          {labels[initial.actor]} · {initial.rules}
        </small>
        {initial.question_id && (
          <Link to={"/workspace/questions/" + initial.question_id}>
            查看已入库题目
          </Link>
        )}
      </div>
      {initial.reason && <p>模型判断 · {initial.reason}</p>}
      {checks?.draft === draft && (
        <p role="status">
          本地检查发现 {checks.issues.length} 项问题，原版本的审查记录仍保留。
        </p>
      )}
      {issues.map((i, k) => (
        <p key={k} className="form-error">
          {i.field === "both" ? "内容" : i.field === "stem" ? "题干" : "答案"} ·
          <button type="button" onClick={() => locate(i)}>
            第 {i.line} 行 · {labels[i.code] || i.code}
          </button>
        </p>
      ))}
      <div className="v3-controls">
        {(["stem", "answer"] as const).map((f) => (
          <Button
            key={f}
            variant={f === field ? "default" : "secondary"}
            onClick={() => setField(f)}
          >
            {f === "stem"
              ? "题干正文"
              : initial.generated
                ? "AI 生成答案"
                : "来源答案"}
          </Button>
        ))}
      </div>
      <div className="trace-grid format-columns">
        <div>
          <h4>{initial.generated ? "模型原始回答" : "原始提取文本"}</h4>
          {!!initial.source.scan_spaces && (
            <p className="muted">
              本题按原图恢复了 {initial.source.scan_spaces} 处空格
            </p>
          )}
          {block && (
            <a
              target="_blank"
              rel="noreferrer"
              href={`/workspace/import/${jid}?version=${encodeURIComponent(initial.version)}&block=${encodeURIComponent(block)}`}
            >
              对照来源 · 第 {initial.pages.join("、")} 页 ↗
            </a>
          )}
          {block && (
            <Evidence
              key={field}
              jid={jid}
              version={initial.version}
              ids={
                field === "stem"
                  ? initial.source.question_blocks
                  : initial.source.answer_blocks
              }
            />
          )}
          <pre>{source || "空"}</pre>
        </div>
        <div>
          <div className="v3-controls">
            {["预览", "源码", "差异"].map((m) => (
              <button
                type="button"
                key={m}
                aria-pressed={m === mode}
                onClick={() => setMode(m)}
              >
                {m}
              </button>
            ))}
          </div>
          {mode === "预览" ? (
            <Markdown content={value || "空"} />
          ) : mode === "源码" ? (
            <>
              {editable && (
                <div>
                  {issues.some(
                    (i) => i.code === "image_source" && i.field === field,
                  ) && (
                    <p className="muted">
                      完整选中一处图片引用，再上传本地图片替换。
                    </p>
                  )}
                  <label>
                    上传私有图片
                    <input
                      type="file"
                      disabled={busy}
                      accept="image/png,image/jpeg,image/webp"
                      onChange={(e) => {
                        const file = e.target.files?.[0];
                        e.target.value = "";
                        if (file) void addImage(file);
                      }}
                    />
                  </label>
                </div>
              )}
              <textarea
                ref={editor}
                aria-label="整理稿 Markdown"
                readOnly={!editable || busy}
                value={value}
                rows={15}
                onChange={(e) => {
                  dirty(true);
                  setDraft({ ...draft, [field]: e.target.value });
                }}
              />
            </>
          ) : source === value ? (
            <p>与原文一致</p>
          ) : (
            <>
              <p>
                从第 {delta.line} 行开始有变化。空格显示为 ·，制表符显示为 →。
              </p>
              <pre className="format-old">− {visible(delta.previous)}</pre>
              <pre className="format-new">＋ {visible(delta.current)}</pre>
            </>
          )}
        </div>
      </div>
      <div className="trace-actions">
        <Button
          variant="secondary"
          disabled={busy}
          onClick={() => void recheck("local")}
        >
          本地格式检查
        </Button>
        {editable && !initial.generated && initial.current === initial.id && (
          <>
            <Button
              variant="secondary"
              disabled={
                busy || draft !== initial.draft || !initial.draft[field].trim()
              }
              onClick={() => void recheck(field)}
            >
              {field === "stem" ? "AI 复查题干" : "AI 复查来源答案"}
            </Button>
            <Button
              variant="secondary"
              disabled={busy || draft !== initial.draft}
              onClick={() => void recheck("all")}
            >
              AI 复查已保存版本
            </Button>
          </>
        )}
        {editable && (
          <Button busy={busy} onClick={() => void adopt()}>
            核对并采用此版本
          </Button>
        )}
      </div>
      {initial.question_id && initial.state === "passed" && !initial.generated &&
        (field === "stem" || initial.source.answer_blocks.length > 0) && (
          <PublishedFormatCheck
            key={field}
            jid={jid}
            rid={initial.id}
            field={field}
            issueLabel={(code) => labels[code] || code}
          />
        )}
    </div>
  );
}
export function FormatReview({ jid }: { jid: number }) {
  const [open, toggle] = useState(false),
    [state, filter] = useState("all"),
    [offset, page] = useState(0),
    [id, setId] = useState(0),
    [dirty, setDirty] = useState(false);
  function select(next: number) {
    setDirty(false);
    setId(next);
  }
  const path = "/v3/imports/" + jid + "/format";
  const q = useQuery({
    queryKey: ["format", jid, state, offset],
    queryFn: () => api<List>(path + "?state=" + state + "&offset=" + offset),
    refetchInterval: (q) => (q.state.data?.counts.waiting ? 1800 : 9000),
  });
  const detail = useQuery({
    queryKey: ["format", jid, id],
    queryFn: () => api<Detail>(path + "/" + id),
    enabled: !!id,
  });
  if (q.isError) return <ErrorState error={q.error} />;
  if (!q.data) return null;
  const { counts, total, items } = q.data;
  if (!counts.passed && !counts.waiting && !counts.review && !id) return null;
  return (
    <section className="panel" id="import-markdown-review">
      <div className="v3-controls">
        <h2>Markdown 审查</h2>
        <Button
          variant="secondary"
          aria-expanded={open}
          onClick={() => toggle(!open)}
        >
          {open ? "收起题目" : "逐题核对"}
        </Button>
      </div>
      <p>
        已通过 {counts.passed} · 模型处理中 {counts.waiting} · 需核对{" "}
        {counts.review}
      </p>
      {open && (
        <>
          <div className="v3-controls">
            {["all", "review", "waiting", "passed"].map((k) => (
              <Button
                key={k}
                variant={state === k ? "default" : "ghost"}
                onClick={() => {
                  filter(k);
                  page(0);
                }}
              >
                {labels[k]}
              </Button>
            ))}
          </div>
          {items.map((r) => (
            <button
              type="button"
              className="format-item"
              key={r.id}
              onClick={() => select(r.id)}
            >
              <strong>
                {r.generated ? "AI 生成 · " : ""}
                {r.title}
              </strong>
              <span>
                {labels[r.state]} ·{" "}
                {r.generated ? "生成稿" : "第 " + r.pages.join("、") + " 页"}
              </span>
            </button>
          ))}
          {!total && <p>此筛选下暂无题目。</p>}
          {(offset > 0 || total > 40) && (
            <div className="v3-controls">
              <Button disabled={!offset} onClick={() => page(offset - 40)}>
                上一组
              </Button>
              <Button
                disabled={offset + 40 >= total}
                onClick={() => page(offset + 40)}
              >
                下一组
              </Button>
            </div>
          )}
        </>
      )}
      <Modal
        wide
        open={!!id}
        title="原文与整理稿"
        onOpenChange={(v) => {
          if (!v && (!dirty || confirm("放弃未保存的整理稿并关闭？")))
            select(0);
        }}
      >
        {detail.isError ? (
          <ErrorState error={detail.error} />
        ) : detail.data ? (
          <Check
            dirty={setDirty}
            key={id}
            jid={jid}
            initial={detail.data}
            select={select}
          />
        ) : (
          <Loading />
        )}
      </Modal>
    </section>
  );
}

type Existing = {
  source: string;
  draft: string;
  version: number;
  expected: string;
  visibility: string;
  locked: boolean;
  blocked: boolean;
  issues: Row["issues"];
  entries: { id: number; label: string; kind: string }[];
};
export function ExistingFormat({ qid }: { qid: number }) {
  const [open, toggle] = useState(false),
    [entry, pick] = useState(0),
    [busy, setBusy] = useState(false);
  const path = "/v3/questions/" + qid + "/format";
  const q = useQuery({
    queryKey: ["existing-format", qid, entry],
    queryFn: () => api<Existing>(path + "?entry=" + entry),
    enabled: open,
    staleTime: 0,
  });
  const v = q.data;
  async function adopt() {
    if (!v) return;
    const warning =
      v.visibility === "public"
        ? entry
          ? "保存后该答案将转为私有。"
          : "公开题目将显示新正文。"
        : "";
    if (!window.confirm(warning + "确认采用此排版并保存新版本？")) return;
    setBusy(true);
    try {
      await post(path, { entry, expected: v.expected });
      await refresh(
        "question",
        "content",
        "answer-library",
        "existing-format",
        "candidate-audit",
      );
      toast("已保存新版本");
      toggle(false);
    } catch (e) {
      errorToast(e);
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      <Button
        variant="ghost"
        onClick={() => {
          pick(0);
          toggle(true);
        }}
      >
        整理排版
      </Button>
      <Modal wide open={open} onOpenChange={toggle} title="整理已有题目">
        <p>
          仅依据现存正文进行本地检查。未对照原始资料，不发送给模型。确认后保存新版本。
        </p>
        {q.isError ? (
          <ErrorState error={q.error} />
        ) : !v ? (
          <Loading />
        ) : (
          <div className="format-check">
            <label>
              整理范围{" "}
              <select
                value={entry}
                disabled={busy}
                onChange={(e) => pick(+e.target.value)}
              >
                <option value={0}>题干正文</option>
                {v.entries.map((e) => (
                  <option key={e.id} value={e.id}>
                    {e.kind === "ai" ? "AI" : "来源"} · {e.label} #{e.id}
                  </option>
                ))}
              </select>
            </label>
            <div className="trace-grid format-columns">
              <div>
                <h4>当前源码 · 版本 {v.version}</h4>
                <pre>{v.source || "空"}</pre>
              </div>
              <div>
                <h4>整理预览</h4>
                <Markdown content={v.draft || "空"} />
                <details>
                  <summary>整理后源码</summary>
                  <pre>{v.draft}</pre>
                </details>
              </div>
            </div>
            {v.issues.map((i, k) => (
              <p key={k}>
                第 {i.line} 行 · {labels[i.code] || i.code}
              </p>
            ))}
            {v.locked ? (
              <p>此答案已锁定。</p>
            ) : v.blocked ? (
              <p>请在编辑器中核对异常内容。</p>
            ) : v.source === v.draft ? (
              <p>没有可自动整理的排版修改。</p>
            ) : (
              <Button busy={busy} onClick={() => void adopt()}>
                采用排版并保存新版本
              </Button>
            )}
          </div>
        )}
      </Modal>
    </>
  );
}
