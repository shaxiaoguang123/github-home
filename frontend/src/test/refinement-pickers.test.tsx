import { useState } from "react";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { beforeEach, expect, it, vi } from "vitest";
import { ProjectMediaPicker } from "../components/ProjectMediaPicker";
import { RelatedQuestionPicker } from "../components/RelatedQuestionPicker";

// Unit tests substitute network responses; real UI/SQLite flows are exercised
// separately by Playwright. No test here claims an upload or publication ran.
const mocks = vi.hoisted(() => ({ api: vi.fn(), upload: vi.fn() }));
vi.mock("../lib/api", async (original) => ({
  ...(await original<typeof import("../lib/api")>()),
  ...mocks,
}));
beforeEach(() => vi.clearAllMocks());
function mount(node: React.ReactNode) {
  return render(
    <QueryClientProvider
      client={
        new QueryClient({ defaultOptions: { queries: { retry: false } } })
      }
    >
      {node}
    </QueryClientProvider>,
  );
}
it("selects an existing private image without changing its publication permission", async () => {
  mocks.api.mockResolvedValue({
    items: [
      {
        id: 2,
        name: "sample.png",
        mime_type: "image/png",
        url: "/api/files/2/download",
        is_public: false,
      },
    ],
    total: 1,
  });
  const changed = vi.fn();
  mount(
    <ProjectMediaPicker
      cover=""
      images={[]}
      onChangeCover={vi.fn()}
      onChangeImages={changed}
    />,
  );
  fireEvent.click(screen.getByRole("button", { name: "从附件选择图片" }));
  fireEvent.click(
    await screen.findByRole("button", { name: "选择图片 sample.png" }),
  );
  expect(changed).toHaveBeenCalledWith(["/api/files/2/download"]);
  expect(
    mocks.api.mock.calls.every(
      ([url, options]) =>
        url.startsWith("/files?") &&
        (!options?.method || options.method === "GET"),
    ),
  ).toBe(true);
  expect(mocks.upload).not.toHaveBeenCalled();
});
it("reorders and removes project image references using buttons", () => {
  function Harness() {
    const [images, setImages] = useState([
      "/api/files/1/download",
      "/api/files/2/download",
    ]);
    return (
      <ProjectMediaPicker
        cover=""
        images={images}
        onChangeCover={vi.fn()}
        onChangeImages={setImages}
      />
    );
  }
  mount(<Harness />);
  fireEvent.click(screen.getByRole("button", { name: "上移图片 2" }));
  expect(screen.getByRole("img", { name: "项目图片 1" })).toHaveAttribute(
    "src",
    "/api/files/2/download",
  );
  fireEvent.click(screen.getByRole("button", { name: "移除图片 1" }));
  expect(screen.getByRole("img", { name: "项目图片 1" })).toHaveAttribute(
    "src",
    "/api/files/1/download",
  );
});
it("links an existing question without creating a duplicate or overwriting its answer", async () => {
  mocks.api.mockResolvedValue({
    items: [{ id: 9, title: "互斥锁", tags: ["线程"] }],
    total: 1,
  });
  const changed = vi.fn();
  mount(<RelatedQuestionPicker ids={[]} onChange={changed} />);
  fireEvent.change(screen.getByRole("textbox", { name: "搜索已有题目" }), {
    target: { value: "互斥锁" },
  });
  fireEvent.click(
    await screen.findByRole("button", { name: "关联题目 互斥锁" }),
  );
  await waitFor(() => expect(changed).toHaveBeenCalledWith([9]));
  expect(
    mocks.api.mock.calls.every(
      ([, options]) => !options?.method || options.method === "GET",
    ),
  ).toBe(true);
});
