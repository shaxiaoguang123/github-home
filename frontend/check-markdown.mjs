// Same GFM, math, sanitization and highlighting as the reader. No browser, network or user scripts.
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import katex from "katex";
import Markdown from "react-markdown";
import {
  remarkPlugins,
  rehypePlugins,
} from "./src/components/markdown/pipeline.mjs";
import { json } from "node:stream/consumers";
const docs = await json(process.stdin);
const results = docs.map((text) => {
  const issues = [];
  const allowed = new Set(text.allowed || []);
  text = text.value ?? text;
  const inspect = () => (tree) => {
    function walk(n) {
      const line = n.position?.start?.line || 1;
      if (n.type === "math" || n.type === "inlineMath") {
        try {
          katex.renderToString(n.value, {
            throwOnError: true,
            trust: false,
            maxExpand: 500,
            maxSize: 50,
          });
        } catch {
          issues.push(["math_render", line]);
        }
      }
      if (n.type === "html" && !/^<!--[^<>\r\n]*-->[ \t]*$/.test(n.value))
        issues.push(["raw_html", line]);
      if (
        (n.type === "image" && !allowed.has(n.url)) ||
        n.type === "imageReference"
      )
        issues.push(["image_source", line]);
      if (n.type === "link" && /^(?:javascript|data|vbscript):/i.test(n.url))
        issues.push(["unsafe_link", line]);
      if (n.type === "code" && n.lang === "mermaid")
        issues.push(["diagram_review", line]);
      if (
        n.type === "table" &&
        n.children.some((r) => r.children.length !== n.align.length)
      )
        issues.push(["table_width", line]);
      n.children?.forEach(walk);
    }
    walk(tree);
  };
  try {
    const html = renderToStaticMarkup(
      createElement(
        Markdown,
        {
          remarkPlugins: [...remarkPlugins, inspect],
          rehypePlugins,
          components: { img: () => "image" },
        },
        text,
      ),
    );
    if (html.includes('class="katex-error"')) issues.push(["math_render", 1]);
    if (!html.trim() && text.trim()) issues.push(["empty_render", 1]);
  } catch {
    issues.push(["render_error", 1]);
  }
  return issues.slice(0, 100);
});
process.stdout.write(JSON.stringify(results));
