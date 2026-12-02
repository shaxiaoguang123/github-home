import { ChangeSet, Text } from "@uiw/react-codemirror";
import { expect, it } from "vitest";
import {
  editorText,
  applySourceEdit,
  sourceOffsets,
  suggestedEdit,
} from "../components/markdown/sourceText";
it("round-trips untouched CRLF/LF/CR and maps Unicode selections independently of editor offsets", () => {
  const raw = "🍃a\r\nb\nc\rd";
  const doc = Text.of(editorText(raw).split("\n"));
  const changes = ChangeSet.of(
    [
      { from: 3, to: 3, insert: "!\nx" },
      { from: 8, to: 9, insert: "z" },
    ],
    doc.length,
  );
  expect(
    applySourceEdit(raw, doc, changes, changes.apply(doc).toString()),
  ).toBe("🍃a!\r\nx\r\nb\nc\rz");
  const offset = sourceOffsets(raw, doc);
  expect(raw.slice(offset(4), offset(7))).toBe("b\nc");
});

it("separates inserted knowledge from both adjacent paragraphs and preserves a selected line ending", () => {
  expect(suggestedEdit("A\nB", 0, 2, "replacement", "rewrite").insert).toBe(
    "replacement\n",
  );
  expect(suggestedEdit("A\nB", 0, 2, "- point", "extract").insert).toBe(
    "\n- point\n\n",
  );
  expect(suggestedEdit("AB", 0, 1, "- point", "extract").insert).toBe(
    "\n\n- point\n\n",
  );
});
