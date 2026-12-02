import { useState } from "react";

const labels: Record<string, string> = {
  title: "标题",
  body: "Markdown 正文",
  answer: "参考答案",
  oral_answer: "口述答案",
  explanation: "解析",
  followups: "追问",
  code: "代码",
  personal_notes: "个人笔记",
  pitfalls: "易错点",
  category_id: "分类",
  tags: "标签",
  difficulty: "难度",
  frequency: "频率",
  source: "来源",
  pinned: "置顶",
  sort_order: "排序",
  extra: "扩展信息",
  attachment_ids: "附件",
};
function valueText(value: unknown, key: string) {
  if (
    key === "extra" &&
    typeof value === "object" &&
    value !== null &&
    !Array.isArray(value)
  ) {
    value = Object.fromEntries(
      Object.entries(value).filter(([k]) => !k.startsWith("_")),
    );
  }
  return typeof value === "string"
    ? value
    : JSON.stringify(value ?? null, null, 2);
}
// Trim identical edge lines; comparing two distant changes keeps the intervening context.
export function changedLines(oldText: string, newText: string) {
  const a = oldText.split("\n"),
    b = newText.split("\n");
  let start = 0,
    endA = a.length,
    endB = b.length;
  while (start < endA && start < endB && a[start] === b[start]) start++;
  while (endA > start && endB > start && a[endA - 1] === b[endB - 1]) {
    endA--;
    endB--;
  }
  return {
    line: start + 1,
    previous: a.slice(start, endA).join("\n"),
    current: b.slice(start, endB).join("\n"),
  };
}
export function RevisionChanges({
  previous,
  current,
}: {
  previous: Record<string, unknown>;
  current: Record<string, unknown>;
}) {
  const [open, setOpen] = useState(false);
  return (
    <details
      className="revision-changes"
      onToggle={(e) => setOpen(e.currentTarget.open)}
    >
      <summary>与当前版本比较</summary>
      {open && <Changes previous={previous} current={current} />}
    </details>
  );
}
function Changes({
  previous,
  current,
}: {
  previous: Record<string, unknown>;
  current: Record<string, unknown>;
}) {
  const keys = Object.keys(labels).filter(
    (k) =>
      k in previous && valueText(previous[k], k) !== valueText(current[k], k),
  );
  if (!keys.length) return <p>可恢复的内容字段相同。</p>;
  return (
    <div>
      {keys.map((k) => {
        const diff = changedLines(
          valueText(previous[k], k),
          valueText(current[k], k),
        );
        return (
          <section key={k}>
            <h3>
              {labels[k]} · 第 {diff.line} 行起
            </h3>
            <div className="revision-columns">
              {(
                [
                  ["历史版本", diff.previous],
                  ["当前版本", diff.current],
                ] as const
              ).map(([label, value]) => (
                <div key={label}>
                  <strong>{label}</strong>
                  <pre>{value.slice(0, 4000) || "（空）"}</pre>
                  {value.length > 4000 && (
                    <small>
                      此处展示前 4,000 字符，共 {value.length.toLocaleString()}{" "}
                      字符
                    </small>
                  )}
                </div>
              ))}
            </div>
          </section>
        );
      })}
    </div>
  );
}
