import { fromMarkdown } from "mdast-util-from-markdown";

type MarkdownNode = { type: string; value?: string; children?: MarkdownNode[] };
function plainText(node: MarkdownNode): string {
  if (
    [
      "code",
      "html",
      "image",
      "imageReference",
      "definition",
      "footnoteDefinition",
    ].includes(node.type)
  )
    return "";
  if (node.type === "text" || node.type === "inlineCode")
    return node.value || "";
  const separator = ["root", "list", "listItem", "blockquote"].includes(
    node.type,
  )
    ? " "
    : "";
  return (node.children || []).map(plainText).join(separator);
}

/** Plain prose for public cards; fenced source belongs only in the article. */
export function markdownExcerpt(source: string, limit: number): string {
  const prose: string[] = [];
  let fence: { marker: string; length: number } | null = null;
  for (const line of source.split(/\r?\n/)) {
    if (fence) {
      const closing = line.match(/^ {0,3}(`+|~+)\s*$/);
      if (
        closing &&
        closing[1][0] === fence.marker &&
        closing[1].length >= fence.length
      )
        fence = null;
      continue;
    }
    const opening = line.match(/^ {0,3}(`{3,}|~{3,})(.*)$/);
    if (opening && !(opening[1][0] === "`" && opening[2].includes("`"))) {
      fence = { marker: opening[1][0], length: opening[1].length };
      continue;
    }
    prose.push(line.replace(/^ {0,3}#{1,6}(?:\s+|$)/, ""));
  }
  const isTableDivider = (line: string) => {
    const cells = line
      .trim()
      .replace(/^\||\|$/g, "")
      .split("|");
    return (
      cells.length > 1 && cells.every((cell) => /^\s*:?-+:?\s*$/.test(cell))
    );
  };
  let inTable = false;
  const readable = prose.map((line, index) => {
    if (isTableDivider(line)) {
      inTable = true;
      return "";
    }
    if (
      isTableDivider(prose[index + 1] || "") ||
      (inTable && line.includes("|"))
    ) {
      inTable = true;
      return line
        .split(/(?<!\\)\|/)
        .map((cell) => cell.trim().replace(/\\\|/g, "|"))
        .filter(Boolean)
        .join(" · ");
    }
    inTable = false;
    return line;
  });
  // Parse links, nested brackets, emphasis and escapes using the same Markdown
  // grammar as our renderer. Image filenames/URLs and executable HTML are not
  // prose; inline code and link labels remain readable without their syntax.
  return plainText(fromMarkdown(readable.join("\n")))
    .replace(/\s+/g, " ")
    .trim()
    .slice(0, Math.max(0, limit));
}
