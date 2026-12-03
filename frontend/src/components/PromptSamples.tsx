import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "../lib/api";
import { Button, ErrorState, Field, Loading } from "./ui";

interface Source {
  import_id: number;
  document_version: string;
  filename: string;
  questions: number;
}
interface Preview {
  sample: {
    inputs: { blocks: [string, string][]; output_contract: string };
    expected: { questions: { question: string; answers: string[] }[] };
  };
  total: number;
  offset: number;
  count: number;
}
export interface Ownership {
  matched_questions: number;
  expected_questions: number;
  extra_questions: number;
  missing_answers: number;
  extra_answers: number;
  misassigned_blocks: number;
  cross_complete: number;
  cross_total: number;
}

export function OwnershipSummary({ metrics: m }: { metrics: Ownership }) {
  return (
    <div className="sample-score">
      <dl>
        <div>
          <dt>命中题首</dt>
          <dd>
            {m.matched_questions} / {m.expected_questions}
          </dd>
        </div>
        <div>
          <dt>跨页完整</dt>
          <dd>
            {m.cross_total
              ? m.cross_complete + " / " + m.cross_total
              : "无跨页题"}
          </dd>
        </div>
        <div>
          <dt>多认题目</dt>
          <dd>{m.extra_questions}</dd>
        </div>
        <div>
          <dt>漏配答案块</dt>
          <dd>{m.missing_answers}</dd>
        </div>
        <div>
          <dt>多配答案块</dt>
          <dd>{m.extra_answers}</dd>
        </div>
        <div>
          <dt>归错题的块</dt>
          <dd>{m.misassigned_blocks}</dd>
        </div>
      </dl>
      <p>跨页完整要求所有答案块顺序一致。归错题的块同时计入漏配和多配。</p>
    </div>
  );
}

const pageSize = 30;
const sourceKey = (source: Source) =>
  source.import_id + ":" + source.document_version;

export function SourceSampler({
  edited,
  current,
  onUse,
}: {
  edited: boolean;
  current: string;
  onUse: (samples: string) => void;
}) {
  const [offset, setOffset] = useState(0);
  const [selected, setSelected] = useState("");
  const [first, setFirst] = useState("1");
  const [limit, setLimit] = useState("5");
  const [preview, setPreview] = useState("");
  const [replace, setReplace] = useState<string | null>(null);
  const [error, setError] = useState("");
  const sources = useQuery({
    queryKey: ["ai", "evaluation-sources", offset],
    queryFn: ({ signal }) =>
      api<{ items: Source[]; total: number }>(
        `/ai/evaluation/sources?offset=${offset}&limit=${pageSize}`,
        { signal },
      ),
    staleTime: 0,
  });
  const source = sources.data?.items.find((s) => sourceKey(s) === selected);
  const sample = useQuery({
    queryKey: ["ai", "evaluation-sample", preview],
    queryFn: ({ signal }) =>
      api<Preview>("/ai/evaluation/sample?" + preview, { signal }),
    enabled: !!preview,
    staleTime: 0,
  });
  function resetPreview() {
    setPreview("");
    setReplace(null);
    setError("");
  }
  function pick(key: string) {
    resetPreview();
    setSelected(key);
    setFirst("1");
    setLimit("5");
  }
  function load() {
    if (!source) return;
    const params = new URLSearchParams({
      import_id: String(source.import_id),
      document_version: source.document_version,
      offset: String(Number(first) - 1),
      limit,
    });
    if (params.toString() === preview) void sample.refetch();
    else setPreview(params.toString());
  }
  function applySample(append: boolean) {
    if (!sample.data) return;
    let items: unknown[] = [];
    if (append) {
      try {
        const parsed = JSON.parse(current);
        if (!Array.isArray(parsed) || parsed.length >= 20) throw new Error();
        items = parsed;
      } catch {
        setError("请先将当前样本整理为少于 20 条的 JSON 数组，再追加。");
        return;
      }
    }
    onUse(JSON.stringify([...items, sample.data.sample], null, 2));
  }
  if (sources.isError)
    return (
      <ErrorState error={sources.error} retry={() => void sources.refetch()} />
    );
  if (!sources.data) return <Loading />;
  if (!sources.data.total)
    return <p>在资料校对台确认题目入库后，就能从对应的原文版本取样。</p>;
  const valid =
    source &&
    Number.isInteger(Number(first)) &&
    Number(first) >= 1 &&
    Number(first) <= source.questions &&
    Number.isInteger(Number(limit)) &&
    Number(limit) >= 1 &&
    Number(limit) <= 20;
  const roles = new Map<string, string>();
  for (const question of sample.data?.sample.expected.questions ?? []) {
    roles.set(
      question.question,
      question.answers.length ? "题首" : "题首 · 无答案块",
    );
    for (const id of question.answers)
      roles.set(id, "答案 → " + question.question);
  }
  return (
    <div className="source-sampler">
      <Field label="已确认资料">
        <select value={selected} onChange={(e) => pick(e.target.value)}>
          <option value="">选择材料与版本</option>
          {sources.data.items.map((s) => (
            <option key={sourceKey(s)} value={sourceKey(s)}>
              {s.filename} · 导入 #{s.import_id} ·{" "}
              {s.document_version.slice(0, 12)} · {s.questions} 题
            </option>
          ))}
        </select>
      </Field>
      {sources.data.total > pageSize && (
        <div className="ai-actions">
          <Button
            variant="secondary"
            disabled={!offset}
            onClick={() => {
              pick("");
              setOffset(offset - pageSize);
            }}
          >
            上一页资料
          </Button>
          <span>
            {offset + 1}–{offset + sources.data.items.length} /{" "}
            {sources.data.total}
          </span>
          <Button
            variant="secondary"
            disabled={offset + pageSize >= sources.data.total}
            onClick={() => {
              pick("");
              setOffset(offset + pageSize);
            }}
          >
            下一页资料
          </Button>
        </div>
      )}
      {source && (
        <>
          <div className="sample-range">
            <Field label="起始题">
              <input
                type="number"
                min={1}
                max={source.questions}
                value={first}
                onChange={(e) => {
                  setFirst(e.target.value);
                  resetPreview();
                }}
              />
            </Field>
            <Field label="取样题数">
              <input
                type="number"
                min={1}
                max={20}
                value={limit}
                onChange={(e) => {
                  setLimit(e.target.value);
                  resetPreview();
                }}
              />
            </Field>
            <Button
              variant="secondary"
              disabled={!valid}
              busy={sample.isFetching}
              onClick={load}
            >
              预览原文
            </Button>
          </div>
          {!valid && (
            <p role="alert">
              起始题可选 1–{source.questions}，取样题数可选 1–20。
            </p>
          )}
          {preview && sample.isError && (
            <p role="alert" className="model-error">
              {sample.error.message}
            </p>
          )}
          {preview && sample.data && !sample.isFetching && !sample.isError && (
            <>
              <h4>
                第 {sample.data.offset + 1}–
                {sample.data.offset + sample.data.count} 题，共{" "}
                {sample.data.total} 题
              </h4>
              <ol
                tabIndex={0}
                className="sample-blocks"
                aria-label="待取样的原文块"
              >
                {sample.data.sample.inputs.blocks.map(([id, text]) => (
                  <li key={id}>
                    <span>
                      <code>{id}</code> · {roles.get(id) ?? "题干"}
                    </span>
                    <div>{text}</div>
                  </li>
                ))}
              </ol>
              {error && (
                <p role="alert" className="model-error">
                  {error}
                </p>
              )}
              {edited ? (
                replace === current ? (
                  <div className="ai-actions">
                    <span>将覆盖正在编辑的整组样本。</span>
                    <Button onClick={() => applySample(false)}>确认替换</Button>
                    <Button variant="ghost" onClick={() => setReplace(null)}>
                      保留原样
                    </Button>
                  </div>
                ) : (
                  <div className="ai-actions">
                    <Button onClick={() => applySample(true)}>
                      追加到已有样本
                    </Button>
                    <Button
                      variant="secondary"
                      onClick={() => setReplace(current)}
                    >
                      替换当前样本
                    </Button>
                  </div>
                )
              ) : (
                <div>
                  <Button onClick={() => applySample(false)}>
                    使用这份样本
                  </Button>
                </div>
              )}
            </>
          )}
        </>
      )}
    </div>
  );
}
