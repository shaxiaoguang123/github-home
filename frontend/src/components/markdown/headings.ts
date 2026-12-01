import type { Element, ElementContent, Root } from "hast";

export const headingId = (text: string) =>
  text
    .toLowerCase()
    .replace(/[^\p{L}\p{N}\s-]/gu, "")
    .trim()
    .replace(/\s+/g, "-");

const element = (
  tagName: string,
  properties: Element["properties"],
  children: ElementContent[],
): Element => ({ type: "element", tagName, properties, children });

function label(node: ElementContent): string {
  if (node.type === "text") return node.value;
  if (node.type !== "element") return "";
  return node.tagName === "img"
    ? String(node.properties.alt || "")
    : node.children.map(label).join("");
}

/** Use the sanitized Markdown tree for both fragment IDs and the reading outline. */
export function withHeadings({
  toc,
  prefix,
  documentTitle,
}: {
  toc: boolean;
  prefix: string;
  documentTitle?: string;
}) {
  return (tree: Root) => {
    const first = tree.children.find((n) => n.type === "element");
    const links: Element[] = [],
      outline: Element[] = [];
    const ids = new Set<string>(),
      targets = new Map<string, string>();
    function walk(node: Root | Element) {
      for (const child of node.children) {
        if (child.type !== "element") continue;
        if (/^h[1-6]$/.test(child.tagName)) {
          const text = label(child),
            slug = headingId(text) || "section";
          const base = [
            "main",
            "root",
            "workspace-main",
            "location",
            "name",
            "document",
            "window",
            "top",
            "self",
            "parent",
            "constructor",
            "__proto__",
          ].includes(slug)
            ? "section-" + slug
            : slug;
          let unique = base;
          for (let n = 2; ids.has(unique); n++) unique = base + "-" + n;
          ids.add(unique);
          // Site landmarks and browser globals keep their own IDs.
          const id = prefix + unique;
          child.properties.id = id;
          if (!targets.has(slug)) targets.set(slug, id);
          targets.set(unique, id);
          if (
            child === first &&
            child.tagName === "h1" &&
            documentTitle?.trim() === text.trim()
          ) {
            // Keep inbound fragment links even when the page header already shows this title.
            child.tagName = "span";
            child.children = [];
          } else if (toc && child.tagName <= "h3") {
            outline.push(
              element(
                "a",
                { href: "#" + id, className: ["toc-" + child.tagName] },
                [{ type: "text", value: text || "章节" }],
              ),
            );
          }
        } else if (child.tagName === "a") links.push(child);
        walk(child);
      }
    }
    walk(tree);
    for (const link of links) {
      const href = link.properties.href;
      if (
        typeof href === "string" &&
        href.startsWith("#") &&
        targets.has(href.slice(1))
      ) {
        link.properties.href = "#" + targets.get(href.slice(1));
      }
    }
    tree.children = [
      element(
        "div",
        { className: ["prose"] },
        tree.children.filter((n) => n.type !== "doctype"),
      ),
    ];
    if (outline.length)
      tree.children.push(
        element(
          "aside",
          { className: ["article-toc"], ariaLabel: "文章目录" },
          [
            element("span", { className: ["eyebrow"] }, [
              { type: "text", value: "目录" },
            ]),
            ...outline,
          ],
        ),
      );
  };
}
