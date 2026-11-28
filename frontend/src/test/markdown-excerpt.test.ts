import { describe, expect, it } from "vitest";
import { markdownExcerpt } from "../lib/markdownExcerpt";

describe("public Markdown excerpts", () => {
  it("removes diagram source before truncation while retaining following prose and technical names", () => {
    const body = [
      "# 从记录到理解",
      "正文介绍 `C++` 与 C#。",
      "```mermaid",
      "flowchart TD",
      "A[不能出现在摘要的节点源码] --> B[另一个节点]".repeat(20),
      "```",
      "这是图表之后仍应显示的正文。",
      "| 动作 | 目的 |",
      "| :--- | ---: |",
      "| 回顾 | 理解 |",
    ].join("\n");
    const excerpt = markdownExcerpt(body, 90);
    expect(excerpt).toBe(
      "从记录到理解 正文介绍 C++ 与 C#。 这是图表之后仍应显示的正文。 动作 · 目的 回顾 · 理解",
    );
    expect(excerpt).not.toMatch(/mermaid|flowchart|节点源码|\||---/);
  });
  it("matches tilde fences and closing fences of the same marker and sufficient length", () => {
    const body = [
      "开头",
      "~~~~text",
      "隐藏的示例",
      "```",
      "仍在波浪线代码块里",
      "~~~~",
      "中间",
      "````md",
      "```mermaid",
      "隐藏的嵌套示例",
      "```",
      "````",
      "结尾",
    ].join("\n");
    expect(markdownExcerpt(body, 100)).toBe("开头 中间 结尾");
  });
});
