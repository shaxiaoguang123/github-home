import { useState } from "react";
import { ChevronLeft, ChevronRight, ListChecks, Search } from "lucide-react";
import { Button, IconButton } from "./ui";

export interface ReviewDraft {
  id: string;
  title: string;
  audit?: { decision: string; reason: string };
  manual_audit_job?: number;
  format_state?: string;
  rationale?: string;
  new_category?: string;
  question_block_ids: string[];
  answer_block_ids: string[];
  source_instruction_ids?: string[];
  source_dependency_ids?: string[];
  answer: string;
  category_id: number | null;
  tags: string[];
  flags?: string[];
  auto_hold?: { reasons: string[]; pages: number[]; block_ids?: string[] };
  chapter?: string;
  duplicate_id?: number | null;
  duplicate_assessment?: {
    comparisons: { question_id: number; relation: "same" | "different" | "uncertain"; reason: string }[];
  };
  gap_suggestions?: {
    block_ids: string[];
    marker?: string;
    reference_block_id?: string;
    first_page: number;
    last_page: number;
    reason:
      | "source_footnote"
      | "before_footnote"
      | "detached_prose"
      | "inside_answer"
      | "before_next_question"
      | "possible_question"
      | "check_layout";
  }[];
  similar_questions?: { id: number; title: string }[];
  similar_overflow?: boolean;
}

export const flagLabels: Record<string, string> = {
  empty_title: "题名缺少可检索文字",
  same_batch_duplicate: "本批有同名题",
  same_batch_similar: "本批有相似题",
  source_gap: "有待核对的原文片段",
  source_dependency: "需核对前置小问",
  source_symbol: "需对照原页核对符号",
  example_boundary: "例题框内题干或解答范围不一致，请核对原页",
  example_external_source: "例题引用了框外图表或页面，请核对材料是否齐全",
  low_confidence: "拆题、归类或复核结论不确定",
  audit_review: "独立复核需人工核对",
  category_unclear: "分类或分类依据不完整",
  category_scope: "原文中的语言线索与主分类不一致",
  category_conflict: "存在多个同名分类",
  commit_capacity: "本轮入库数量已满",
  page_unassigned: "同页仍有未归属原文",
  scan_wrap_review: "题干折行附近有待核对的扫描标记",
  tag_conflict: "标签为空或别名冲突",
  format_review: "Markdown 待核对",

  ocr_uncertain: "识别文字待核对",
  uncertain_boundary: "边界待核对",
  reference_review: "疑似参考文献或延伸阅读已移至未归属区，请核对",
  answer_mismatch: "答案可能错配",
  code_truncated: "代码不完整",
  unresolved_image: "图片待核对",
  unresolved_table: "表格待核对",
  duplicate_candidate: "可能重复",
};

function risks(d: ReviewDraft, available: Set<string>) {
  return [
    ...new Set([
      ...[...(d.flags || []), ...(d.auto_hold?.reasons || [])].map(
        (f) => flagLabels[f] || f,
      ),
      ...(d.gap_suggestions?.some(
        (g) =>
          g.reason === "source_footnote" ||
          g.block_ids.some((id) => available.has(id)),
      )
        ? ["原文片段待确认"]
        : []),
      ...(d.duplicate_id || d.similar_questions?.length ? ["可能重复"] : []),
      ...(!d.answer_block_ids.length && !d.flags?.includes("uncertain_boundary")
        ? ["无原始答案"]
        : []),
    ]),
  ];
}

export function ReviewQueue({
  rows,
  active,
  checked,
  setChecked,
  show,
  available,
  pageFor,
}: {
  rows: ReviewDraft[];
  active?: string;
  checked: string[];
  setChecked: (ids: string[]) => void;
  show: (draft: ReviewDraft) => void;
  available: Set<string>;
  pageFor: (id: string) => number | undefined;
}) {
  const [q, setQuery] = useState("");
  const [flagged, setFlagged] = useState(false);
  const visible = rows.filter(
    (d) =>
      (!flagged || risks(d, available).length > 0) &&
      d.title.toLocaleLowerCase().includes(q.trim().toLocaleLowerCase()),
  );
  const position = visible.findIndex((d) => d.id === active);
  const all =
    visible.length > 0 && visible.every((d) => checked.includes(d.id));
  return (
    <section className="sr-queue" aria-label="复核队列">
      <div className="sr-queue-head">
        <h2>
          <ListChecks size={19} aria-hidden="true" /> 复核队列{" "}
          <small>{rows.length}</small>
        </h2>
        <div className="sr-queue-tools">
          <label className="sr-search">
            <Search size={15} aria-hidden="true" />
            <input
              type="search"
              aria-label="搜索本次草稿"
              placeholder="搜索题目"
              value={q}
              onChange={(e) => setQuery(e.target.value)}
            />
          </label>
          <label>
            <input
              type="checkbox"
              checked={flagged}
              onChange={(e) => setFlagged(e.target.checked)}
            />{" "}
            仅看待复核
          </label>
        </div>
      </div>
      {visible.length > 0 && (
        <div className="sr-controls sr-queue-select">
          <label>
            <input
              type="checkbox"
              checked={all}
              onChange={() => {
                const ids = new Set(visible.map((d) => d.id));
                setChecked(
                  all
                    ? checked.filter((id) => !ids.has(id))
                    : [...new Set([...checked, ...ids])],
                );
              }}
            />{" "}
            全选当前结果（{visible.length}）
          </label>
          <Button
            variant="ghost"
            size="sm"
            onClick={() =>
              setChecked([
                ...new Set([
                  ...checked,
                  ...visible
                    .filter((d) => !risks(d, available).length)
                    .map((d) => d.id),
                ]),
              ])
            }
          >
            选择正常结果
          </Button>
          <span className="sr-paging">
            <IconButton
              label="上一道草稿"
              disabled={position < 1}
              onClick={() => show(visible[position - 1])}
            >
              <ChevronLeft size={16} />
            </IconButton>
            {position + 1} / {visible.length}
            <IconButton
              label="下一道草稿"
              disabled={position >= visible.length - 1}
              onClick={() => show(visible[position + 1])}
            >
              <ChevronRight size={16} />
            </IconButton>
          </span>
        </div>
      )}
      <div className="sr-queue-list">
        {visible.map((d) => {
          const pages = [
            ...new Set(
              [...d.question_block_ids, ...d.answer_block_ids]
                .map(pageFor)
                .filter(Boolean),
            ),
          ];
          return (
            <div className="sr-item" key={d.id} data-active={d.id === active}>
              <input
                type="checkbox"
                aria-label={`选择草稿 ${d.title}`}
                checked={checked.includes(d.id)}
                onChange={(e) =>
                  setChecked(
                    e.target.checked
                      ? [...checked, d.id]
                      : checked.filter((id) => id !== d.id),
                  )
                }
              />
              <button
                aria-label={d.title}
                aria-pressed={d.id === active}
                onClick={() => show(d)}
              >
                <span>{d.title}</span>
                <small>
                  {[
                    pages.length ? `第 ${pages.join("、")} 页` : "",
                    ...risks(d, available),
                  ]
                    .filter(Boolean)
                    .join(" · ")}
                </small>
              </button>
            </div>
          );
        })}
      </div>
      {!visible.length && (
        <p className="muted">
          {rows.length
            ? "没有匹配的草稿。"
            : "选择一个原文块作为第一道题的题干。"}
        </p>
      )}
    </section>
  );
}
