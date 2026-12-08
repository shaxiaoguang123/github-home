import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link, useSearchParams } from "react-router-dom";
import { api, put, post, download, refresh } from "../lib/api";
import { useDebounce } from "../lib/hooks";
import { errorToast, toast } from "../lib/store";
import {
  Button,
  Field,
  Loading,
  ErrorState,
  Empty,
  PageHead,
  PanelBody,
  SectionTitle,
} from "./ui";

interface Item {
  id: number;
  title: string;
}
interface Page<T> {
  items: T[];
  total: number;
}
interface Profile {
  dossier: string;
  contribution: string;
  github_repo: string;
  check_interval: string;
  checked_at?: string;
  check_result?: string;
}
interface Snapshot {
  id: number;
  source: string;
  kind: string;
  active: boolean;
  commit_sha: string;
}
interface Evidence {
  id: number;
  path: string;
  line_start: number;
  line_end: number;
  body: string;
}
interface Association {
  question_id: number;
  confirmed: boolean;
  target: boolean;
  evidence_ids: number[];
  title: string;
  stale_evidence: boolean;
  stale_answer: boolean;
  has_approved_answer: boolean;
}
interface Training {
  items: Association[];
  confirmed: number;
  approved: number;
  mastered: number;
  coverage: number | null;
  sessions: number;
  answers: number;
  stale: number;
}
interface ImportItem {
  id: number;
  filename: string;
  options: { document_version?: string };
}
const kinds: Record<string, string> = {
  source: "项目源码",
  resume: "简历声明",
  notes: "文档说明",
  report: "测试报告",
  official: "官方参考资料",
};

export function ProjectDossier() {
  const [location, setLocation] = useSearchParams();
  const pid = Number(location.get("project")) || 0;
  const search = location.get("q") || "";
  const setPid = (value: number) =>
    setLocation((previous) => {
      const next = new URLSearchParams(previous);
      if (value) next.set("project", String(value));
      else next.delete("project");
      return next;
    });
  const setSearch = (value: string) =>
    setLocation(
      (previous) => {
        const next = new URLSearchParams(previous);
        if (value) next.set("q", value);
        else next.delete("q");
        return next;
      },
      { replace: true },
    );
  const term = useDebounce(search, 250);
  const list = useQuery({
    queryKey: ["dossier-projects", term],
    queryFn: () =>
      api<Page<Item>>(
        "/content?kind=project&page_size=100&q=" + encodeURIComponent(term),
      ),
  });
  return (
    <div className="dossier-workspace">
      <PageHead
        title="项目技术档案"
        description="在同一个项目中整理架构、个人贡献、资料证据和相关题目。"
        actions={
          <Button asChild variant="secondary">
            <Link
              to={
                pid
                  ? `/workspace/content/project?item=${pid}`
                  : "/workspace/content/project"
              }
            >
              返回项目
            </Link>
          </Button>
        }
      />
      <section className="panel">
        <PanelBody>
          <div className="form-row">
            <Field label="查找项目">
              <input
                value={search}
                onChange={(e) => setSearch(e.target.value)}
              />
            </Field>
            {list.isError ? (
              <ErrorState error={list.error} />
            ) : list.isLoading ? (
              <Loading />
            ) : (
              <Field label="选择项目">
                <select value={pid} onChange={(e) => setPid(+e.target.value)}>
                  <option value={0}>选择已有项目</option>
                  {list.data?.items.map((x) => (
                    <option key={x.id} value={x.id}>
                      {x.title}
                    </option>
                  ))}
                </select>
              </Field>
            )}
          </div>
          {!pid && (
            <Empty
              title="请选择项目"
              description="可先在项目管理中创建项目，再添加私人简历、源码和知识点。"
            />
          )}
          {pid > 0 && <Dossier key={pid} pid={pid} />}
        </PanelBody>
      </section>
    </div>
  );
}
export function Dossier({ pid }: { pid: number }) {
  const url = "/v2/projects/" + pid;
  const profile = useQuery({
    queryKey: ["project-profile", pid],
    refetchInterval: (q) =>
      q.state.data?.profile.check_result === "等待同步" ? 2500 : false,
    queryFn: () => api<{ profile: Profile; snapshots: Snapshot[] }>(url),
  });
  if (profile.isError) return <ErrorState error={profile.error} />;
  if (!profile.data) return <Loading />;
  return (
    <ProjectForms
      pid={pid}
      url={url}
      initial={profile.data.profile}
      snapshots={profile.data.snapshots}
    />
  );
}
function ProjectForms({
  pid,
  url,
  initial,
  snapshots,
}: {
  pid: number;
  url: string;
  initial: Profile;
  snapshots: Snapshot[];
}) {
  const [profile, setProfile] = useState(initial),
    [kind, setKind] = useState("source"),
    [file, setFile] = useState<File | null>(null),
    [doc, setDoc] = useState(0);
  const [filter, setFilter] = useState(""),
    [term, setTerm] = useState(""),
    [offset, setOffset] = useState(0),
    [busy, setBusy] = useState(false);
  const [question, setQuestion] = useState<Item | null>(null),
    [selected, setSelected] = useState<number[]>([]),
    [target, setTarget] = useState(false),
    [confirmed, setConfirmed] = useState(true),
    [sources, setSources] = useState(false),
    [jid, setJid] = useState(0);
  const needle = useDebounce(filter, 250),
    questionText = useDebounce(term, 250);
  const imports = useQuery({
    queryKey: ["dossier-imports"],
    queryFn: () => api<Page<ImportItem>>("/import?limit=200"),
  });
  const evid = useQuery({
    queryKey: ["project-evidence", pid, needle, offset],
    queryFn: () =>
      api<Evidence[]>(
        url + "/evidence?q=" + encodeURIComponent(needle) + "&offset=" + offset,
      ),
  });
  const data = useQuery({
    queryKey: ["project-links", pid],
    queryFn: () => api<Training>(url + "/training"),
  });
  const qs = useQuery({
    queryKey: ["link-candidates", questionText],
    queryFn: () =>
      api<Page<Item>>(
        "/content?kind=question&page_size=40&q=" +
          encodeURIComponent(questionText),
      ),
  });
  const job = useQuery({
    queryKey: ["project-recommendation", jid],
    queryFn: () => api("/ai/jobs/" + jid),
    enabled: !!jid,
    refetchInterval: (q) =>
      ["queued", "running"].includes(q.state.data?.status || "queued")
        ? 2000
        : false,
  });
  async function run(fn: () => Promise<unknown>) {
    if (busy) return;
    setBusy(true);
    try {
      await fn();
      await refresh();
      toast("已保存");
    } catch (e) {
      errorToast(e);
    } finally {
      setBusy(false);
    }
  }
  function edit(q: Item) {
    setQuestion(q);
    const x = data.data?.items.find((i) => i.question_id === q.id);
    setSelected(x?.evidence_ids || []);
    setTarget(x?.target || false);
    setConfirmed(x?.confirmed ?? true);
  }
  function selectedIds(id: number) {
    setSelected((prev) =>
      prev.includes(id) ? prev.filter((i) => i !== id) : [...prev, id],
    );
  }
  const training = data.data;
  return (
    <div className="dossier-forms">
      <SectionTitle as="h3">技术档案</SectionTitle>
      <Field label="架构、取舍与成果">
        <textarea
          rows={7}
          value={profile.dossier}
          onChange={(e) => setProfile({ ...profile, dossier: e.target.value })}
        />
      </Field>
      <Field label="我确认的个人贡献">
        <textarea
          rows={5}
          value={profile.contribution}
          onChange={(e) =>
            setProfile({ ...profile, contribution: e.target.value })
          }
        />
      </Field>
      <Field label="GitHub 仓库（owner/repo）">
        <input
          value={profile.github_repo}
          onChange={(e) =>
            setProfile({
              ...profile,
              github_repo: e.target.value
                .trim()
                .replace(/^https:\/\/github\.com\//, "")
                .replace(/\/$/, ""),
            })
          }
        />
      </Field>
      <Field label="检查仓库版本">
        <select
          value={profile.check_interval}
          onChange={(e) =>
            setProfile({ ...profile, check_interval: e.target.value })
          }
        >
          {Object.entries({
            off: "仅手动",
            startup: "启动时",
            daily: "每日",
            weekly: "每周",
          }).map(([k, v]) => (
            <option key={k} value={k}>
              {v}
            </option>
          ))}
        </select>
      </Field>
      <div className="form-row">
        <Button
          busy={busy}
          onClick={() => void run(() => put(url, profilePayload(profile)))}
        >
          保存档案
        </Button>
        <Button
          variant="secondary"
          disabled={!initial.github_repo || busy}
          onClick={() => void run(() => post(url + "/check"))}
        >
          同步已保存的仓库
        </Button>
      </div>
      {initial.check_result && (
        <small>
          {initial.checked_at} · {initial.check_result}
        </small>
      )}
      <SectionTitle as="h3">项目资料</SectionTitle>
      <Field label="资料类型">
        <select value={kind} onChange={(e) => setKind(e.target.value)}>
          {Object.entries(kinds).map(([k, v]) => (
            <option key={k} value={k}>
              {v}
            </option>
          ))}
        </select>
      </Field>
      <Field label="文本或源码 ZIP">
        <input
          type="file"
          accept=".md,.txt,.zip,.cpp,.py,.ts,.js,.java,.go,.rs,.c,.hpp,.h"
          onChange={(e) => setFile(e.target.files?.[0] || null)}
        />
      </Field>
      <Button
        disabled={!file || busy}
        onClick={() =>
          void run(async () => {
            if (!file) return;
            const body = new FormData();
            body.set("file", file);
            body.set("kind", kind);
            await api(url + "/sources", { method: "POST", body });
          })
        }
      >
        建立资料快照
      </Button>
      {kind !== "source" && (
        <>
          <Field label="从已解析的文档引用">
            <select value={doc} onChange={(e) => setDoc(+e.target.value)}>
              <option value={0}>选择导入记录</option>
              {imports.data?.items
                .filter((i) => i.options.document_version)
                .map((i) => (
                  <option key={i.id} value={i.id}>
                    {i.filename}
                  </option>
                ))}
            </select>
          </Field>
          <Button
            disabled={!doc || busy}
            onClick={() =>
              void run(() =>
                post(url + "/documents", {
                  kind,
                  import_id: doc,
                  version: imports.data?.items.find((i) => i.id === doc)
                    ?.options.document_version,
                }),
              )
            }
          >
            索引文档版本
          </Button>
        </>
      )}
      <details>
        <summary>资料快照（{snapshots.length}）</summary>
        {snapshots.map((s) => (
          <p key={s.id}>
            #{s.id} · {s.source} · {s.active ? "当前版本" : "历史版本"}{" "}
            {s.commit_sha.slice(0, 8)}
          </p>
        ))}
      </details>
      <SectionTitle as="h3">关联已有题目</SectionTitle>
      <Field label="按题名或标签查找">
        <input value={term} onChange={(e) => setTerm(e.target.value)} />
      </Field>
      <Field label="选择知识点">
        <select
          value={question?.id || 0}
          onChange={(e) => {
            const q = qs.data?.items.find((x) => x.id === +e.target.value);
            if (q) edit(q);
          }}
        >
          <option value={0}>选择一道题目</option>
          {question && !qs.data?.items.some((x) => x.id === question.id) && (
            <option value={question.id}>{question.title}</option>
          )}
          {qs.data?.items.map((q) => (
            <option value={q.id} key={q.id}>
              {q.title}
            </option>
          ))}
        </select>
      </Field>
      <Field label="检索证据">
        <input
          value={filter}
          onChange={(e) => {
            setFilter(e.target.value);
            setOffset(0);
          }}
        />
      </Field>
      {evid.isError ? (
        <ErrorState error={evid.error} />
      ) : (
        evid.data?.map((e) => (
          <details key={e.id}>
            <summary>
              {e.path} · 行 {e.line_start}–{e.line_end}
            </summary>
            <pre>{e.body}</pre>
            <label>
              <input
                type="checkbox"
                checked={selected.includes(e.id)}
                onChange={() => selectedIds(e.id)}
              />
              引用证据 #{e.id}
            </label>
          </details>
        ))
      )}
      <div className="form-row">
        <Button
          size="sm"
          variant="ghost"
          disabled={offset === 0}
          onClick={() => setOffset(offset - 40)}
        >
          上一页证据
        </Button>
        <Button
          size="sm"
          variant="ghost"
          disabled={evid.data?.length !== 40}
          onClick={() => setOffset(offset + 40)}
        >
          下一页证据
        </Button>
      </div>
      <p>
        已选证据{" "}
        {selected.map((id) => (
          <button
            key={id}
            onClick={() => selectedIds(id)}
            aria-label={"移除证据 " + id}
          >
            #{id} ×
          </button>
        ))}
      </p>
      <label>
        <input
          type="checkbox"
          checked={confirmed}
          onChange={(e) => setConfirmed(e.target.checked)}
        />
        确认与项目有关
      </label>
      <label>
        <input
          type="checkbox"
          checked={target}
          onChange={(e) => setTarget(e.target.checked)}
        />
        计入覆盖目标
      </label>
      <div className="form-row">
        <Button
          disabled={!question || busy}
          onClick={() =>
            void run(() =>
              put(url + "/links", {
                question_id: question?.id,
                evidence_ids: selected,
                target,
                confirmed,
              }),
            )
          }
        >
          保存题目关联
        </Button>
        <Button
          variant="secondary"
          disabled={busy || !filter.trim()}
          onClick={() =>
            void run(async () => {
              const j = await post(url + "/recommend", { query: filter });
              setJid(j.job_id);
            })
          }
        >
          用检索词推荐关联
        </Button>
      </div>
      {job.data && (
        <div aria-live="polite">
          推荐任务 #{jid} · {job.data.status} {job.data.error_code}
          {job.data.results?.[0]?.links?.map(
            (x: {
              question_id: number;
              evidence_ids: number[];
              reason: string;
            }) => (
              <p key={x.question_id}>
                {x.reason}{" "}
                <Button
                  size="sm"
                  onClick={() => {
                    edit({
                      id: x.question_id,
                      title: "题目 #" + x.question_id,
                    });
                    setSelected(x.evidence_ids);
                  }}
                >
                  复核题目 #{x.question_id}
                </Button>
              </p>
            ),
          )}
        </div>
      )}
      <SectionTitle as="h3">项目专项训练</SectionTitle>
      {training && (
        <>
          <p>
            已确认 {training.confirmed} 题 · 已有项目答案 {training.answers} 题
            · 答案完成率 {rate(training.approved, training.confirmed)} · 掌握率{" "}
            {rate(training.mastered, training.confirmed)} · 目标覆盖率{" "}
            {training.coverage === null
              ? "暂无覆盖率"
              : rate(training.coverage, 1)}{" "}
            · 证据待复核 {training.stale} 题 · 已建练习 {training.sessions} 次
          </p>
          {training.items.map((x) => (
            <p key={x.question_id}>
              <button
                onClick={() => edit({ id: x.question_id, title: x.title })}
              >
                {x.title}
              </button>{" "}
              ·{" "}
              {x.stale_evidence
                ? "证据已更新"
                : x.confirmed
                  ? "已关联"
                  : "待确认"}{" "}
              {x.stale_answer
                ? " · 项目答案需要复核"
                : x.has_approved_answer
                  ? " · 项目答案已确认"
                  : ""}
            </p>
          ))}
        </>
      )}
      <Button asChild variant="secondary">
        <Link to={"/workspace/practice?project=" + pid}>开始项目专项练习</Link>
      </Button>
      <SectionTitle as="h3">导出档案</SectionTitle>
      <label>
        <input
          type="checkbox"
          checked={sources}
          onChange={(e) => setSources(e.target.checked)}
        />
        包含私人源码和简历原文
      </label>
      <Button
        variant="secondary"
        onClick={() =>
          void download(
            url + "/export?include_sources=" + sources,
            "project-" + pid + ".json",
          ).catch(errorToast)
        }
      >
        下载 JSON
      </Button>
    </div>
  );
}
function rate(n: number, d: number) {
  return d ? Math.round((n * 100) / d) + "%" : "暂无";
}
function profilePayload({
  dossier,
  contribution,
  github_repo,
  check_interval,
}: Profile) {
  return { dossier, contribution, github_repo, check_interval };
}
