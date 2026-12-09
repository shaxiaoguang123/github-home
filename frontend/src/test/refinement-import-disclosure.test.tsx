import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { ImportExecutionSection } from "../components/ImportExecutionSection";

function progress(open: boolean, id = "one") {
  return (
    <ImportExecutionSection key={id} defaultOpen={open}>
      <button>格式审查</button>
    </ImportExecutionSection>
  );
}

describe("import execution disclosure during polling", () => {
  it("follows task state until the owner makes an explicit choice", () => {
    const view = render(progress(true));
    const details = view.container.querySelector("details")!;
    expect(details.open).toBe(true);
    view.rerender(progress(false));
    expect(details.open).toBe(false);
  });

  it("keeps manually opened records available after audit status changes", async () => {
    const user = userEvent.setup();
    const view = render(progress(false));
    await user.click(screen.getByText("识别进度与任务记录"));
    view.rerender(progress(true));
    view.rerender(progress(false));
    expect(view.container.querySelector("details")!.open).toBe(true);
    expect(screen.getByRole("button", { name: "格式审查" })).toBeVisible();
  });

  it("respects a closed panel while polling and resets for another import", async () => {
    const user = userEvent.setup();
    const view = render(progress(true));
    await user.click(screen.getByText("识别进度与任务记录"));
    view.rerender(progress(false));
    view.rerender(progress(true));
    expect(view.container.querySelector("details")!.open).toBe(false);
    view.rerender(progress(true, "another"));
    expect(view.container.querySelector("details")!.open).toBe(true);
  });
});
