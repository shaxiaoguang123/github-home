import { describe, it, expect, vi } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Link } from "react-router-dom";
import * as TooltipPrimitive from "@radix-ui/react-tooltip";
import { Button, Modal, Empty, Tabs, Field } from "../components/ui";
import { DelimitedInput } from "../components/DelimitedInput";
import {
  Markdown,
  plainText,
  headingId,
} from "../components/markdown/Renderer";
import { MarkdownEditor } from "../components/markdown/Editor";
import { Highlight } from "../components/CommandPalette";
import {
  formatTime,
  safeUrl,
  todayISO,
  zonedInput,
  zonedToISO,
} from "../lib/hooks";
import { useUI } from "../lib/store";
const Wrapper = ({ children }: { children: React.ReactNode }) => (
  <TooltipPrimitive.Provider>
    <MemoryRouter>{children}</MemoryRouter>
  </TooltipPrimitive.Provider>
);
describe("accessible controls", () => {
  it("keeps the exact password name when hints and validation messages are present", () => {
    const { rerender } = render(
      <Field label="密码" hint="至少 10 个字符，请使用独立的强密码。">
        <input type="password" aria-describedby="password-error" />
        <span id="password-error">密码长度不足</span>
      </Field>,
    );
    const input = screen.getByLabelText("密码", { exact: true });
    expect(input).toHaveAccessibleName("密码");
    expect(input).toHaveAccessibleDescription(
      "密码长度不足 至少 10 个字符，请使用独立的强密码。",
    );
    expect(
      screen.getByText("至少 10 个字符，请使用独立的强密码。"),
    ).toHaveAttribute("id");
    rerender(
      <Field label="密码">
        <input type="password" />
      </Field>,
    );
    expect(screen.getByLabelText("密码", { exact: true })).toHaveAccessibleName(
      "密码",
    );
    expect(screen.getByLabelText("密码", { exact: true })).not.toHaveAttribute(
      "aria-describedby",
    );
  });
  it("gives wrapped text controls a stable label without swallowing their hint", () => {
    render(
      <Field label="标签" hint="多个标签用逗号分隔">
        <DelimitedInput value={["原创"]} onChange={() => {}} />
      </Field>,
    );
    const input = screen.getByRole("textbox", { name: "标签" });
    expect(input).toHaveValue("原创");
    expect(input).toHaveAccessibleDescription("多个标签用逗号分隔");
  });
  it("renders asChild as exactly one slotted Link without throwing", () => {
    render(
      <Button asChild>
        <Link to="/notes">
          <span>探索笔记</span>
        </Link>
      </Button>,
      { wrapper: Wrapper },
    );
    expect(screen.getByRole("link", { name: "探索笔记" })).toHaveAttribute(
      "href",
      "/notes",
    );
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });
  it("disables submissions while saving", () => {
    const click = vi.fn();
    render(
      <Button busy disabled={false} onClick={click}>
        保存
      </Button>,
    );
    fireEvent.click(screen.getByRole("button"));
    expect(click).not.toHaveBeenCalled();
    expect(screen.getByRole("button")).toBeDisabled();
  });
  it("provides empty-state action as a real interactive control", () => {
    const add = vi.fn();
    render(
      <Empty
        title="还没有笔记"
        description="开始记录"
        action={<Button onClick={add}>新建笔记</Button>}
      />,
    );
    fireEvent.click(screen.getByRole("button", { name: "新建笔记" }));
    expect(add).toHaveBeenCalledOnce();
  });
  it("exposes tab selection and triggers state change", () => {
    const change = vi.fn();
    render(
      <Tabs
        value="new"
        onChange={change}
        items={[
          { value: "new", label: "新题" },
          { value: "due", label: "待复习" },
        ]}
      />,
    );
    expect(screen.getByRole("tab", { name: "新题" })).toHaveAttribute(
      "aria-selected",
      "true",
    );
    fireEvent.click(screen.getByRole("tab", { name: "待复习" }));
    expect(change).toHaveBeenCalledWith("due");
  });
  it("closes accessible dialog with Escape", async () => {
    const close = vi.fn();
    render(
      <Modal open onOpenChange={close} title="编辑资料">
        <input aria-label="资料名" />
      </Modal>,
      { wrapper: Wrapper },
    );
    expect(
      screen.getByRole("dialog", { name: "编辑资料" }),
    ).toBeInTheDocument();
    await waitFor(() =>
      expect(screen.getByRole("textbox", { name: "资料名" })).toHaveFocus(),
    );
    await userEvent.keyboard("{Escape}");
    await waitFor(() => expect(close).toHaveBeenCalledWith(false));
  });
});
describe("safe Markdown rendering", () => {
  it("removes raw HTML and script injection", () => {
    const { container } = render(
      <Markdown
        content={
          '# 标题\n<script>alert(1)</script>\n<img src=x onerror="alert(1)">\n\n正常内容'
        }
      />,
      { wrapper: Wrapper },
    );
    expect(container.querySelector("script")).toBeNull();
    expect(container.querySelector("[onerror]")).toBeNull();
    expect(screen.getByText("正常内容")).toBeInTheDocument();
  });
  it("never loads external tracking images automatically", () => {
    const { container } = render(
      <Markdown content="![跟踪](https://example.com/track.png)" />,
      { wrapper: Wrapper },
    );
    expect(container.querySelector("img")).toBeNull();
    expect(screen.getByRole("link", { name: /查看原图/ })).toHaveAttribute(
      "href",
      "https://example.com/track.png",
    );
  });
  it("permits authorized local attachment URLs", () => {
    render(<Markdown content="![流程图](/api/files/3/download)" />, {
      wrapper: Wrapper,
    });
    expect(screen.getByRole("img", { name: "流程图" })).toHaveAttribute(
      "src",
      "/api/files/3/download",
    );
  });
  it("renders GFM tables and math while keeping headings navigable", () => {
    const { container } = render(
      <Markdown
        toc
        content={
          "## 复习计划\n\n| 天数 | 次数 |\n| --- | --- |\n| 1 | 2 |\n\n$E = mc^2$"
        }
      />,
      { wrapper: Wrapper },
    );
    expect(screen.getByRole("table")).toBeInTheDocument();
    expect(container.querySelector(".katex")).not.toBeNull();
    expect(screen.getByRole("link", { name: "复习计划" })).toHaveAttribute(
      "href",
      "#复习计划",
    );
  });
  it("copies highlighted code as plain text", () => {
    expect(
      plainText([
        <span key="a">const</span>,
        " answer = ",
        <span key="b">42</span>,
        ";",
      ]),
    ).toBe("const answer = 42;");
  });
  it("normalizes heading anchors for Chinese and code symbols", () => {
    expect(headingId("C++ 内存 管理")).toBe("c-内存-管理");
  });
  it("rejects dangerous link protocols", () => {
    expect(safeUrl("javascript:alert(1)")).toBeUndefined();
    expect(safeUrl("data:text/html,hi")).toBeUndefined();
    expect(safeUrl("/notes/1")).toBe("/notes/1");
  });
  it("highlights search strings as text without interpreting regex or HTML", () => {
    const { container } = render(
      <Highlight text="理解 C++ 内存与 <script>" query="C++" />,
    );
    expect(container.querySelector("mark")).toHaveTextContent("C++");
    expect(container.querySelector("script")).toBeNull();
  });
});
describe("editor and persistent presentation state", () => {
  it("uses latest save callback after editor rerenders", async () => {
    const oldSave = vi.fn(),
      newSave = vi.fn();
    const { rerender } = render(
      <MarkdownEditor value="初稿" onChange={() => {}} onSave={oldSave} />,
      { wrapper: Wrapper },
    );
    rerender(
      <MarkdownEditor value="新稿" onChange={() => {}} onSave={newSave} />,
    );
    const input = document.querySelector(".cm-content")!;
    fireEvent.keyDown(input, { key: "s", code: "KeyS", ctrlKey: true });
    await waitFor(() => expect(newSave).toHaveBeenCalledOnce());
    expect(oldSave).not.toHaveBeenCalled();
  });
  it("persists only theme preference and updates visual theme", () => {
    useUI.getState().setTheme("dark");
    expect(localStorage.getItem("margin-theme")).toBe("dark");
    expect(document.documentElement.dataset.theme).toBe("dark");
    useUI.getState().setTheme("light");
  });
  it("reflects low-motion preference in document state", () => {
    useUI.getState().setMotion("low");
    expect(document.documentElement.dataset.motion).toBe("low");
    useUI.getState().setMotion("standard");
  });
  it("uses configured timezone for civil dates and review schedules", () => {
    expect(todayISO(new Date("2026-11-28T17:00:00Z"), "Asia/Shanghai")).toBe(
      "2026-11-29",
    );
    expect(todayISO(new Date("2026-11-28T17:00:00Z"), "America/New_York")).toBe(
      "2026-11-28",
    );
    expect(zonedInput("2026-11-28T09:00:00Z", "Asia/Shanghai")).toBe(
      "2026-11-28T17:00",
    );
    expect(zonedToISO("2026-11-28T17:00", "Asia/Shanghai")).toBe(
      "2026-11-28T09:00:00.000Z",
    );
  });
  it("formats elapsed time without allowing negative duration", () => {
    expect(formatTime(-5)).toBe("00:00:00");
    expect(formatTime(3661)).toBe("01:01:01");
  });
});
