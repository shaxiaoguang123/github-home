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

const structure = (tree) =>
  JSON.stringify(tree, (key, value) =>
    key === "position" ? undefined : value,
  );

function normalizeEmphasis(tree, text) {
  const edits = [];
  function visit(node) {
    if (node.type !== "paragraph" && node.type !== "heading") {
      node.children?.forEach(visit);
      return;
    }
    const children = [];
    for (let i = 0; i < node.children.length; i++) {
      const [open, body, close] = node.children.slice(i, i + 3);
      const tag =
        open.type === "html" &&
        /^<(i|em|b|strong)>$/i.exec(open.value)?.[1].toLowerCase();
      if (
        tag &&
        body?.type === "text" &&
        close?.type === "html" &&
        close.value.toLowerCase() === `</${tag}>`
      ) {
        const from = open.position.start.offset;
        const end = close.position.end.offset;
        const inner = text.slice(
          open.position.end.offset,
          close.position.start.offset,
        );
        if (
          inner &&
          inner === body.value &&
          inner === inner.trim() &&
          !/[\r\n]/.test(inner)
        ) {
          const strong = tag === "b" || tag === "strong";
          const mark = strong ? "**" : "*";
          edits.push({ from, end, value: mark + inner + mark });
          children.push({
            type: strong ? "strong" : "emphasis",
            children: [body],
          });
          i += 2;
          continue;
        }
      }
      children.push(open);
    }
    node.children = children;
  }
  visit(tree);
  if (!edits.length) return;
  let cursor = 0;
  const parts = [];
  for (const { from, end, value } of edits) {
    parts.push(text.slice(cursor, from), value);
    cursor = end;
  }
  return parts.join("") + text.slice(cursor);
}

function check(text, allowed) {
  const issues = [];
  let tree;
  const inspect = () => (parsed) => {
    tree = parsed;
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
      if (n.type === "html" && !/^<!--[^<>\r\n]*-->[ \t]*$/.test(n.value)) {
        const image = /^\s*<img(?=[\s/>])[^<>\r\n]*>\s*$/i.test(n.value);
        issues.push([image ? "image_source" : "raw_html", line]);
      }
      if (
        (n.type === "image" && !allowed.has(n.url)) ||
        n.type === "imageReference"
      )
        issues.push(["image_source", line]);
      if (
        (n.type === "link" || n.type === "definition") &&
        /^(?:javascript|data|vbscript):/i.test(n.url)
      )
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
  return { value: text, issues: issues.slice(0, 100), tree };
}

function documentReferences(value) {
  let tree;
  const capture = () => (root) => {
    tree = root;
    return { type: "root", children: [] };
  };
  renderToStaticMarkup(
    createElement(Markdown, { remarkPlugins: [...remarkPlugins, capture] }, value),
  );
  const nodes = tree.children;
  let end = nodes.length;
  const last = nodes.at(-1);
  if (last?.type === "html" && /^<!--\s*vim:[^<>\r\n]*-->$/.test(last.value))
    end--;
  let start = end;
  while (start > 0 && nodes[start - 1].type === "definition") start--;
  if (start === end) return {};

  const range = (node) => [node.position.start.line, node.position.end.line];
  const tail = new Set(nodes.slice(start, end));
  const firstDefinitions = new Map();
  const uses = [];
  function visit(node) {
    if (node.type === "definition" && !firstDefinitions.has(node.identifier))
      firstDefinitions.set(node.identifier, node);
    if (node.type === "linkReference" || node.type === "imageReference")
      uses.push(node);
    node.children?.forEach(visit);
  }
  visit(tree);
  return {
    layout: nodes.slice(start).map(range),
    uses: uses.flatMap((node) => {
      const definition = firstDefinitions.get(node.identifier);
      return tail.has(definition)
        ? [[...range(node), ...range(definition)]]
        : [];
    }),
  };
}

const docs = await json(process.stdin);
const results = docs.map(({ value, allowed, normalize, document_references }) => {
  if (document_references) {
    try {
      return documentReferences(value);
    } catch {
      return {};
    }
  }
  const images = new Set(allowed);
  const original = check(value, images);
  if (normalize && original.tree && /<(?:i|em|b|strong)>/i.test(value)) {
    const expected = original.tree;
    const draft = normalizeEmphasis(expected, value);
    if (draft) {
      const converted = check(draft, images);
      // Reparse to verify delimiter flanking and the surrounding Markdown structure.
      if (
        structure(converted.tree) === structure(expected) &&
        !converted.issues.some(([code]) => code === "render_error")
      ) {
        return { value: draft, issues: converted.issues };
      }
    }
  }
  return { value, issues: original.issues };
});
process.stdout.write(JSON.stringify(results));
