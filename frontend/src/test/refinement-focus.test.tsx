import { useState } from "react";
import { describe, expect, it, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Modal, Toasts } from "../components/ui";
import { useToasts } from "../lib/store";

function CreateDocument() {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button onClick={() => setOpen(true)}>新建文档</button>
      <Modal open={open} onOpenChange={setOpen} title="创建文档">
        <input autoFocus aria-label="文档标题" />
        <button onClick={() => setOpen(false)}>取消创建</button>
      </Modal>
    </>
  );
}

describe("dialog focus restoration", () => {
  it("returns to the real trigger when a child has native autoFocus, including reopening", async () => {
    const user = userEvent.setup();
    render(<CreateDocument />);
    const trigger = screen.getByRole("button", { name: "新建文档" });
    for (let attempt = 0; attempt < 2; attempt++) {
      await user.click(trigger);
      await waitFor(() =>
        expect(screen.getByRole("textbox", { name: "文档标题" })).toHaveFocus(),
      );
      await user.keyboard("{Escape}");
      await waitFor(() =>
        expect(screen.queryByRole("dialog")).not.toBeInTheDocument(),
      );
      await waitFor(() => expect(trigger).toHaveFocus());
    }
  });

  it("returns focus after the in-dialog cancel action", async () => {
    const user = userEvent.setup();
    render(<CreateDocument />);
    const trigger = screen.getByRole("button", { name: "新建文档" });
    await user.click(trigger);
    await user.click(screen.getByRole("button", { name: "取消创建" }));
    await waitFor(() =>
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument(),
    );
    await waitFor(() => expect(trigger).toHaveFocus());
  });
});

describe("compact operation feedback", () => {
  it("keeps the latest success and every dismissible error on a phone", async () => {
    const media = window.matchMedia("(max-width: 800px)");
    vi.spyOn(window, "matchMedia").mockReturnValue({ ...media, matches: true });
    useToasts.setState({
      items: [
        { id: 1, text: "图片已加入" },
        { id: 2, text: "内容已保存" },
        { id: 3, text: "上传失败，请重试", error: true },
        { id: 4, text: "内容已公开" },
      ],
    });
    const user = userEvent.setup();
    render(<Toasts />);
    expect(screen.queryByText("图片已加入")).not.toBeInTheDocument();
    expect(screen.queryByText("内容已保存")).not.toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent("内容已公开");
    const error = screen.getByRole("alert");
    expect(error).toHaveTextContent("上传失败，请重试");
    await user.click(error.querySelector("button")!);
    await waitFor(() =>
      expect(screen.queryByRole("alert")).not.toBeInTheDocument(),
    );
    expect(screen.getByRole("status")).toHaveTextContent("内容已公开");
    useToasts.setState({ items: [] });
  });
});
