import { render } from "@testing-library/react";
import { describe, test, expect } from "vitest";
import * as Tooltip from "@radix-ui/react-tooltip";
import { Markdown } from "../components/markdown/Renderer";

describe("reading outline", () => {
  test("uses sanitized headings and resolves duplicates, symbols, links, setext and code", () => {
    const text =
      "```text\n# fake\n```\n\n## **你好** [链接](https://example.com)\n\n你好 链接\n---------\n\n## 你好 链接-2\n\n### !!!\n\n# `C++`";
    const { container } = render(
      <Tooltip.Provider>
        <Markdown content={text} toc />
      </Tooltip.Provider>,
    );
    const links = [
      ...container.querySelectorAll<HTMLAnchorElement>(".article-toc a"),
    ];
    const ids = links.map((a) => decodeURIComponent(a.hash.slice(1)));
    expect(ids).toEqual([
      "你好-链接",
      "你好-链接-2",
      "你好-链接-2-2",
      "section",
      "c",
    ]);
    expect(ids.map((id) => document.getElementById(id)?.textContent)).toEqual(
      links.map((a) => a.textContent),
    );
  });
});
