import type { ChangeSet, Text } from "@uiw/react-codemirror";

export const editorText = (raw: string) => raw.replace(/\r\n?/g, "\n");

export function sourceOffsets(raw: string, doc: Text) {
  if (!raw.includes("\r")) return (pos: number) => pos;
  const starts = [0];
  for (const end of raw.matchAll(/\r\n|[\r\n]/g))
    starts.push(end.index + end[0].length);
  return (pos: number) => {
    const line = doc.lineAt(pos);
    return starts[line.number - 1] + pos - line.from;
  };
}

// CodeMirror uses one unit per line break. Preserve untouched bytes in mixed-ending documents.
export function applySourceEdit(
  raw: string,
  before: Text,
  changes: ChangeSet,
  next: string,
) {
  if (!raw.includes("\r")) return next;
  const sourcePos = sourceOffsets(raw, before);
  const parts: string[] = [];
  let last = 0;
  changes.iterChanges((from, to, _fromB, _toB, inserted) => {
    const at = sourcePos(from);
    const line = before.lineAt(from);
    const lineEnd = sourcePos(line.to);
    const separator =
      raw.slice(lineEnd, lineEnd + 2).match(/^(\r\n|[\r\n])/)?.[0] ||
      raw.match(/\r\n|[\r\n]/)?.[0] ||
      "\n";
    parts.push(
      raw.slice(last, at),
      inserted.sliceString(0, inserted.length, separator),
    );
    last = sourcePos(to);
  });
  parts.push(raw.slice(last));
  return parts.join("");
}

export function suggestedEdit(
  source: string,
  from: number,
  to: number,
  markdown: string,
  action: "rewrite" | "extract",
) {
  const proposed = editorText(markdown);
  if (action === "rewrite") {
    const end = source.slice(from, to).match(/\n+$/)?.[0] || "";
    return {
      from,
      to,
      insert: end ? proposed.replace(/\n+$/, "") + end : proposed,
    };
  }
  const before = source.slice(0, to),
    after = source.slice(to);
  const prefix = before.endsWith("\n\n")
    ? ""
    : before.endsWith("\n")
      ? "\n"
      : "\n\n";
  const suffix =
    !after || after.startsWith("\n\n")
      ? ""
      : after.startsWith("\n")
        ? "\n"
        : "\n\n";
  return { from: to, to, insert: prefix + proposed.trimEnd() + suffix };
}
