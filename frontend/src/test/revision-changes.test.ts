import { describe, expect, it } from "vitest";
import { changedLines } from "../components/RevisionChanges";
describe("version comparison", () => {
  it("preserves indentation and isolates middle additions, removals and repeated lines", () => {
    expect(changedLines("a\n  b\nc", "a\n  x\nc")).toEqual({
      line: 2,
      previous: "  b",
      current: "  x",
    });
    expect(changedLines("a\nb", "a\na\nb")).toEqual({
      line: 2,
      previous: "",
      current: "a",
    });
    expect(changedLines("a\nb", "b")).toEqual({
      line: 1,
      previous: "a",
      current: "",
    });
  });
});
