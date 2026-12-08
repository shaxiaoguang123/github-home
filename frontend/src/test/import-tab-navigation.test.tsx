import { useState } from "react";
import {
  Link,
  RouterProvider,
  createMemoryRouter,
  useLocation,
} from "react-router-dom";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  DraftNavigation,
  useDraftGuard,
  useRecoverableChanges,
} from "../components/DraftNavigation";
import {
  beginDraftSession,
  endDraftSession,
  readDraft,
} from "../lib/privateDrafts";

beforeEach(() => beginDraftSession("synthetic-import-tab-navigation"));
afterEach(() => {
  cleanup();
  endDraftSession(false);
});

function mountGuard(from: string, to: string, keep = vi.fn(() => true)) {
  const discard = vi.fn();
  function Screen() {
    useDraftGuard({ dirty: true, keep, discard });
    return (
      <>
        <Link to={to}>切换位置</Link>
        <DraftNavigation />
      </>
    );
  }
  const router = createMemoryRouter([{ path: "*", element: <Screen /> }], {
    initialEntries: [from],
  });
  render(<RouterProvider router={router} />);
  return { router, keep, discard };
}

describe("import tab navigation and recovery", () => {
  it.each(["correct", "smart", "preview"])(
    "keeps a dirty editor before switching to the %s tab within its job",
    async (tab) => {
      const from = "/workspace/import/7?ocrPage=2&task=11&unit=1";
      const to =
        `/workspace/import/7?unit=1&task=11&tab=${tab}` +
        (tab === "correct" ? "&ocrPage=2" : "");
      const { router, keep, discard } = mountGuard(from, to);
      fireEvent.click(screen.getByRole("link", { name: "切换位置" }));
      await waitFor(() =>
        expect(router.state.location.search).toBe(to.slice(to.indexOf("?"))),
      );
      expect(keep).toHaveBeenCalled();
      expect(discard).not.toHaveBeenCalled();
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    },
  );

  it.each(["unavailable storage", "throwing storage"])(
    "keeps the leave protection when recovery encounters %s",
    async (failure) => {
      const from = "/workspace/import/7?tab=smart";
      const keep = vi.fn(() => {
        if (failure === "throwing storage") throw new Error("Storage denied");
        return false;
      });
      const { router, discard } = mountGuard(
        from,
        "/workspace/import/7?tab=preview",
        keep,
      );
      fireEvent.click(screen.getByRole("link", { name: "切换位置" }));
      await waitFor(() =>
        expect(
          screen.getByRole("dialog", { name: "离开编辑页面？" }),
        ).toBeVisible(),
      );
      expect(router.state.location.search).toBe("?tab=smart");
      expect(keep).toHaveBeenCalled();
      expect(discard).not.toHaveBeenCalled();
      fireEvent.click(screen.getByRole("button", { name: "继续编辑" }));
      await waitFor(() =>
        expect(screen.queryByRole("dialog")).not.toBeInTheDocument(),
      );
      expect(router.state.location.search).toBe("?tab=smart");
    },
  );

  it("does not leave when only one of two active editors can retain its draft", async () => {
    const firstKeep = vi.fn(() => true);
    const secondKeep = vi.fn(() => false);
    const discard = vi.fn();
    function Editors() {
      useDraftGuard({ dirty: true, keep: firstKeep, discard });
      useDraftGuard({ dirty: true, keep: secondKeep, discard });
      return (
        <>
          <Link to="?tab=correct">文字校对</Link>
          <DraftNavigation />
        </>
      );
    }
    const router = createMemoryRouter([{ path: "*", element: <Editors /> }], {
      initialEntries: ["/workspace/import/7?tab=smart"],
    });
    render(<RouterProvider router={router} />);
    fireEvent.click(screen.getByRole("link", { name: "文字校对" }));
    await waitFor(() =>
      expect(
        screen.getByRole("dialog", { name: "离开编辑页面？" }),
      ).toBeVisible(),
    );
    expect(router.state.location.search).toBe("?tab=smart");
    expect(firstKeep).toHaveBeenCalled();
    expect(secondKeep).toHaveBeenCalled();
    expect(discard).not.toHaveBeenCalled();
  });

  it.each([
    ["candidate", "candidate=c2"],
    ["version", "version=v2"],
    ["task", "task=12"],
    ["unit", "unit=2"],
    ["page", "page=3"],
    ["changed OCR page", "ocrPage=3"],
    ["unknown query", "scope=other"],
  ])(
    "does not bypass the guard for a changed %s context",
    async (_, change) => {
      const params = new URLSearchParams(
        "tab=correct&candidate=c1&version=v1&task=11&unit=1&page=2&ocrPage=2",
      );
      const from = "/workspace/import/7?" + params;
      for (const [key, value] of new URLSearchParams(change))
        params.set(key, value);
      params.set("tab", "smart");
      const { router, keep } = mountGuard(
        from,
        "/workspace/import/7?" + params,
      );
      fireEvent.click(screen.getByRole("link", { name: "切换位置" }));
      await waitFor(() =>
        expect(
          screen.getByRole("dialog", { name: "离开编辑页面？" }),
        ).toBeVisible(),
      );
      expect(router.state.location.search).toBe(from.slice(from.indexOf("?")));
      expect(keep).not.toHaveBeenCalled();
    },
  );

  it.each([
    ["another job", "/workspace/import/8?tab=smart&ocrPage=2"],
    ["another page", "/workspace/notebooks?tab=smart&ocrPage=2"],
    ["unknown tab", "/workspace/import/7?tab=other&ocrPage=2"],
    ["duplicate tab", "/workspace/import/7?tab=smart&tab=correct&ocrPage=2"],
    ["removed tab", "/workspace/import/7?ocrPage=2"],
    ["removed OCR page in correction", "/workspace/import/7?tab=correct"],
  ])("retains the normal confirmation for %s", async (_, to) => {
    const from = "/workspace/import/7?tab=preview&ocrPage=2";
    const { router, keep } = mountGuard(from, to);
    fireEvent.click(screen.getByRole("link", { name: "切换位置" }));
    await waitFor(() =>
      expect(
        screen.getByRole("dialog", { name: "离开编辑页面？" }),
      ).toBeVisible(),
    );
    expect(router.state.location.pathname + router.state.location.search).toBe(
      from,
    );
    expect(keep).not.toHaveBeenCalled();
  });

  it("flushes an unsaved review before unmounting and restores it on return", async () => {
    const key = "review:7:synthetic-version";
    function ReviewEditor() {
      const [title, setTitle] = useState(
        () => readDraft<{ title: string }>(key)?.title || "",
      );
      useRecoverableChanges(key, title ? { title } : null, false);
      return (
        <label>
          合成题目
          <input
            value={title}
            onChange={(event) => setTitle(event.target.value)}
          />
        </label>
      );
    }
    function Tabs() {
      const location = useLocation();
      const smart = new URLSearchParams(location.search).get("tab") === "smart";
      return (
        <>
          <Link to="?tab=smart">复核</Link>
          <Link to="?tab=correct">文字校对</Link>
          {smart ? <ReviewEditor /> : <p>校对区域</p>}
          <DraftNavigation />
        </>
      );
    }
    const router = createMemoryRouter([{ path: "*", element: <Tabs /> }], {
      initialEntries: ["/workspace/import/7?tab=smart"],
    });
    render(<RouterProvider router={router} />);
    fireEvent.change(screen.getByLabelText("合成题目"), {
      target: { value: "立即切换之前的未保存编辑" },
    });
    fireEvent.click(screen.getByRole("link", { name: "文字校对" }));
    expect(await screen.findByText("校对区域")).toBeVisible();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(readDraft(key)).toEqual({ title: "立即切换之前的未保存编辑" });
    fireEvent.click(screen.getByRole("link", { name: "复核" }));
    expect(await screen.findByLabelText("合成题目")).toHaveValue(
      "立即切换之前的未保存编辑",
    );
  });
});
