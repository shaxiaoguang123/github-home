import type { ReactNode } from "react";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import * as Tooltip from "@radix-ui/react-tooltip";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { AnonymousReadContext } from "../components/AnonymousReadContext";
import { PublicationPanel } from "../components/PublicationPanel";
import { RestoreContentDialog } from "../components/RestoreContentDialog";
import { Markdown } from "../components/markdown/Renderer";
import { ContentEditor } from "../pages/Content";
import { beginDraftSession, endDraftSession } from "../lib/privateDrafts";
import type { Content } from "../lib/types";

// These are component/network-boundary regressions. SQLite authorization and
// actual browser publication are tested separately, not claimed by these mocks.
const mocks = vi.hoisted(() => ({
  api: vi.fn(),
  patch: vi.fn(),
  post: vi.fn(),
  refresh: vi.fn(),
  errorToast: vi.fn(),
}));
vi.mock("../lib/api", async (original) => ({
  ...(await original<typeof import("../lib/api")>()),
  api: mocks.api,
  patch: mocks.patch,
  post: mocks.post,
  refresh: mocks.refresh,
}));
vi.mock("../lib/store", async (original) => ({
  ...(await original<typeof import("../lib/store")>()),
  errorToast: mocks.errorToast,
}));
// Keep the actual sanitized Markdown renderer. The source editor is unrelated
// to version/publication behavior and does not need a CodeMirror instance here.
vi.mock("../components/markdown/Deferred", async () => ({
  Markdown: (await import("../components/markdown/Renderer")).Markdown,
  MarkdownEditor: ({
    value,
    label,
    onChange,
  }: {
    value: string;
    label: string;
    onChange: (value: string) => void;
  }) => (
    <textarea
      aria-label={label}
      value={value}
      onChange={(event) => onChange(event.target.value)}
    />
  ),
}));

const blobDescriptor = Object.getOwnPropertyDescriptor(URL, "createObjectURL");
const revokeDescriptor = Object.getOwnPropertyDescriptor(
  URL,
  "revokeObjectURL",
);
const blobUrl = "blob:http://localhost/anonymous-image";
const createObjectURL = vi.fn(() => blobUrl);
const revokeObjectURL = vi.fn();
beforeEach(() => {
  for (const mock of Object.values(mocks)) mock.mockReset();
  mocks.refresh.mockResolvedValue(undefined);
  createObjectURL.mockClear();
  revokeObjectURL.mockClear();
  Object.defineProperty(URL, "createObjectURL", {
    configurable: true,
    value: createObjectURL,
  });
  Object.defineProperty(URL, "revokeObjectURL", {
    configurable: true,
    value: revokeObjectURL,
  });
  beginDraftSession("refinement-publication");
});
afterEach(() => {
  // Unmount image effects before restoring jsdom's absent blob URL methods.
  cleanup();
  endDraftSession(false);
  if (blobDescriptor)
    Object.defineProperty(URL, "createObjectURL", blobDescriptor);
  else Reflect.deleteProperty(URL, "createObjectURL");
  if (revokeDescriptor)
    Object.defineProperty(URL, "revokeObjectURL", revokeDescriptor);
  else Reflect.deleteProperty(URL, "revokeObjectURL");
});

const content = (overrides: Partial<Content> = {}): Content => ({
  id: 7,
  version: 1,
  kind: "article",
  title: "公开版本测试",
  body: "公开正文",
  answer: "",
  oral_answer: "",
  explanation: "",
  followups: "",
  code: "",
  personal_notes: "",
  pitfalls: "",
  category_id: null,
  tags: [],
  difficulty: "medium",
  frequency: 3,
  source: "",
  visibility: "private",
  status: "draft",
  pinned: false,
  sort_order: 0,
  extra: {},
  attachment_ids: [],
  created_at: "2026-12-08T00:00:00Z",
  updated_at: "2026-12-08T00:00:00Z",
  ...overrides,
});
const check = (overrides: Record<string, unknown> = {}) => ({
  content_id: 7,
  version: 1,
  published: false,
  public_url: "/blog/7",
  attachments: [],
  warnings: [],
  blockers: [],
  ...overrides,
});
function mount(
  node: ReactNode,
  client = new QueryClient({
    defaultOptions: { queries: { retry: false, staleTime: Infinity } },
  }),
) {
  return render(
    <QueryClientProvider client={client}>
      <Tooltip.Provider>
        <MemoryRouter initialEntries={["/workspace/editor/7"]}>
          {node}
        </MemoryRouter>
      </Tooltip.Provider>
    </QueryClientProvider>,
  );
}
function panel() {
  return (
    <PublicationPanel
      contentId={7}
      version={1}
      dirty={false}
      busy={false}
      prepare={async () => content()}
      onChangeContent={vi.fn()}
    />
  );
}
async function openPreview() {
  fireEvent.click(screen.getByRole("button", { name: "检查并发布" }));
  fireEvent.click(await screen.findByRole("button", { name: "访客预览" }));
}

it("fetches both visitor content and images without credentials and renders only a blob image", async () => {
  mocks.api.mockResolvedValue(check({ published: true }));
  const visitorContent = content({
    body: "![已授权图片](/api/files/9/download)",
  });
  const fetcher = vi
    .spyOn(globalThis, "fetch")
    .mockImplementation(async (url) =>
      String(url) === "/api/public/content/7"
        ? new Response(JSON.stringify(visitorContent), {
            headers: { "content-type": "application/json" },
          })
        : new Response("synthetic image", {
            headers: { "content-type": "image/png" },
          }),
    );
  const { unmount } = mount(panel());
  await openPreview();
  const image = await screen.findByRole("img", { name: "已授权图片" });
  expect(image).toHaveAttribute("src", blobUrl);
  expect(fetcher).toHaveBeenCalledWith(
    "/api/public/content/7",
    expect.objectContaining({ credentials: "omit", cache: "no-store" }),
  );
  expect(fetcher).toHaveBeenCalledWith(
    "/api/files/9/download",
    expect.objectContaining({ credentials: "omit", cache: "no-store" }),
  );
  expect(fetcher).toHaveBeenCalledTimes(2);
  unmount();
  expect(revokeObjectURL).toHaveBeenCalledWith(blobUrl);
});

it.each([
  { status: 404, type: "application/json" },
  { status: 200, type: "text/html" },
])(
  "does not fall back to an authenticated image after $status/$type",
  async ({ status, type }) => {
    const fetcher = vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response("Unavailable", {
        status,
        headers: { "content-type": type },
      }),
    );
    const { container } = mount(
      <AnonymousReadContext.Provider value>
        <Markdown content="![私人图片](/api/files/12/download?download=1#image)" />
      </AnonymousReadContext.Provider>,
    );
    expect(
      await screen.findByText("访客无法读取此图片，请核对发布权限。"),
    ).toBeInTheDocument();
    expect(container.querySelector("img")).toBeNull();
    expect(createObjectURL).not.toHaveBeenCalled();
    expect(fetcher).toHaveBeenCalledExactlyOnceWith(
      "/api/files/12/download",
      expect.objectContaining({ credentials: "omit" }),
    );
  },
);

it("shows anonymous content failure without substituting an administrator's content response", async () => {
  mocks.api.mockResolvedValue(check({ published: true }));
  const fetcher = vi
    .spyOn(globalThis, "fetch")
    .mockResolvedValue(new Response("Not found", { status: 404 }));
  mount(panel());
  await openPreview();
  expect(
    await screen.findByText(
      "访客暂时无法访问。请检查内容发布状态及公开模块开关。",
    ),
  ).toBeInTheDocument();
  expect(screen.queryByText("公开正文")).not.toBeInTheDocument();
  expect(fetcher).toHaveBeenCalledExactlyOnceWith(
    "/api/public/content/7",
    expect.objectContaining({ credentials: "omit" }),
  );
  expect(mocks.api.mock.calls.map(([path]) => path)).toEqual([
    "/content/7/publication-check",
  ]);
});

it("uses credential-free attachment buttons for query/hash URLs and blocks other private API links", async () => {
  const fetcher = vi
    .spyOn(globalThis, "fetch")
    .mockResolvedValue(new Response("Not found", { status: 404 }));
  const { container } = mount(
    <AnonymousReadContext.Provider value>
      <Markdown content="[下载资料](/api/files/12/download?download=1#page=2)\n\n[原始资料](/api/import/12/source)" />
    </AnonymousReadContext.Provider>,
  );
  expect(container.querySelector('a[href^="/api/"]')).toBeNull();
  const download = screen.getByRole("button", { name: "下载资料" });
  fireEvent(download, new MouseEvent("auxclick", { bubbles: true, button: 1 }));
  expect(fetcher).not.toHaveBeenCalled();
  fireEvent.click(download);
  await waitFor(() => expect(mocks.errorToast).toHaveBeenCalled());
  expect(fetcher).toHaveBeenCalledExactlyOnceWith(
    "/api/files/12/download",
    expect.objectContaining({ credentials: "omit", cache: "no-store" }),
  );
  expect(createObjectURL).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "原始资料" }));
  expect(fetcher).toHaveBeenCalledTimes(1);
  expect(mocks.errorToast).toHaveBeenLastCalledWith(
    expect.objectContaining({ message: "访客预览不提供私人资料链接。" }),
  );
});

it.each(["absolute", "protocol-relative"])(
  "keeps same-origin %s images and attachments inside anonymous fetches",
  async (form) => {
    const origin =
      form === "absolute"
        ? window.location.origin
        : `//${window.location.host}`;
    const fetcher = vi
      .spyOn(globalThis, "fetch")
      .mockImplementation(async (url) =>
        String(url) === "/api/files/12/download"
          ? new Response("synthetic image", {
              headers: { "content-type": "image/png" },
            })
          : new Response("Not found", { status: 404 }),
      );
    const { container } = mount(
      <AnonymousReadContext.Provider value>
        <Markdown
          content={`![同源图片](${origin}/api/files/12/download?size=large#image)\n\n[同源附件](${origin}/api/files/13/download?download=1#page=2)\n\n[私有原件](${origin}/api/import/12/source)`}
        />
      </AnonymousReadContext.Provider>,
    );
    expect(
      await screen.findByRole("img", { name: "同源图片" }),
    ).toHaveAttribute("src", blobUrl);
    expect(container.querySelector("a[href]")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "同源附件" }));
    await waitFor(() => expect(mocks.errorToast).toHaveBeenCalled());
    expect(fetcher).toHaveBeenCalledWith(
      "/api/files/12/download",
      expect.objectContaining({ credentials: "omit", cache: "no-store" }),
    );
    expect(fetcher).toHaveBeenCalledWith(
      "/api/files/13/download",
      expect.objectContaining({ credentials: "omit", cache: "no-store" }),
    );
    expect(fetcher).toHaveBeenCalledTimes(2);
    fireEvent.click(screen.getByRole("button", { name: "私有原件" }));
    expect(fetcher).toHaveBeenCalledTimes(2);
  },
);

it("does not reinterpret or automatically download non-origin API-shaped URLs", () => {
  const fetcher = vi.spyOn(globalThis, "fetch");
  const external =
    "https://reference.example/api/files/12/download?file=1#page=2";
  const protocolRelative = "//reference.example/api/files/13/download";
  const { container } = mount(
    <AnonymousReadContext.Provider value>
      <Markdown
        content={`![外部图片](${external})\n\n[外部资料](${external})\n\n[外部相对资料](${protocolRelative})`}
      />
    </AnonymousReadContext.Provider>,
  );
  expect(screen.getByRole("link", { name: "外部资料" })).toHaveAttribute(
    "href",
    external,
  );
  expect(screen.getByRole("link", { name: "外部相对资料" })).toHaveAttribute(
    "href",
    protocolRelative,
  );
  expect(screen.getByRole("link", { name: /查看原图/ })).toHaveAttribute(
    "href",
    external,
  );
  expect(
    screen.queryByRole("button", { name: /外部资料/ }),
  ).not.toBeInTheDocument();
  expect(container.querySelector("img")).toBeNull();
  expect(fetcher).not.toHaveBeenCalled();
});

it("discards a previous successful check when rechecking fails and cannot publish from it", async () => {
  mocks.api
    .mockResolvedValueOnce(check())
    .mockRejectedValueOnce(new Error("检查连接失败"));
  mount(panel());
  fireEvent.click(screen.getByRole("button", { name: "检查并发布" }));
  expect(
    await screen.findByRole("button", { name: "确认公开发布" }),
  ).toBeEnabled();
  fireEvent.click(screen.getByRole("button", { name: "重新检查" }));
  expect(await screen.findByText("检查连接失败")).toBeInTheDocument();
  expect(
    screen.queryByRole("button", { name: "确认公开发布" }),
  ).not.toBeInTheDocument();
  expect(mocks.patch).not.toHaveBeenCalled();
  expect(mocks.post).not.toHaveBeenCalled();
});

it("rejects a publication check for a different content ID", async () => {
  mocks.api.mockResolvedValue(check({ content_id: 8 }));
  mount(panel());
  fireEvent.click(screen.getByRole("button", { name: "检查并发布" }));
  expect(
    await screen.findByText("发布检查对应的内容已改变，请重新进入当前内容。"),
  ).toBeInTheDocument();
  expect(
    screen.queryByRole("button", { name: "确认公开发布" }),
  ).not.toBeInTheDocument();
  expect(mocks.patch).not.toHaveBeenCalled();
});

it("refreshes a clean editor's stale server version before publication instead of trapping it in recheck", async () => {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, staleTime: Infinity } },
  });
  client.setQueryData(["content-detail", "7"], content());
  const updated = content({ version: 2, title: "另一标签页的已保存版本" });
  mocks.api.mockImplementation(async (path) => {
    if (path === "/content/7") return updated;
    if (path === "/content/7/publication-check") return check({ version: 2 });
    if (path === "/categories") return { items: [], total: 0 };
    return [];
  });
  mocks.patch.mockResolvedValue(
    content({
      ...updated,
      version: 3,
      visibility: "public",
      status: "published",
    }),
  );
  const { unmount } = mount(
    <Routes>
      <Route path="/workspace/editor/:id" element={<ContentEditor />} />
    </Routes>,
    client,
  );
  fireEvent.click(await screen.findByRole("button", { name: "检查并发布" }));
  await waitFor(() =>
    expect(screen.getByRole("button", { name: "确认公开发布" })).toBeEnabled(),
  );
  expect(client.getQueryData<Content>(["content-detail", "7"])?.version).toBe(
    2,
  );
  expect(screen.getByDisplayValue(updated.title)).toBeInTheDocument();
  expect(
    screen.queryByText("内容已修改，请重新检查后继续发布。"),
  ).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "确认公开发布" }));
  await waitFor(() =>
    expect(mocks.patch).toHaveBeenCalledWith("/content/7", {
      version: 2,
      visibility: "public",
      status: "published",
    }),
  );
  unmount();
  client.clear();
});

it("restores privately by default and requires an explicit republication choice", async () => {
  const restore = vi.fn().mockResolvedValue(undefined);
  const { rerender } = render(
    <RestoreContentDialog
      open
      onOpenChange={vi.fn()}
      label="公开文章"
      canRepublish
      onRestore={restore}
    />,
  );
  fireEvent.click(screen.getByRole("button", { name: "恢复为私有草稿" }));
  await waitFor(() => expect(restore).toHaveBeenLastCalledWith(false));
  await waitFor(() => expect(screen.getByRole("checkbox")).toBeEnabled());
  fireEvent.click(screen.getByRole("checkbox"));
  fireEvent.click(screen.getByRole("button", { name: "恢复并重新公开" }));
  await waitFor(() => expect(restore).toHaveBeenLastCalledWith(true));
  rerender(
    <RestoreContentDialog
      open
      onOpenChange={vi.fn()}
      label="私有笔记"
      canRepublish={false}
      onRestore={restore}
    />,
  );
  expect(screen.queryByRole("checkbox")).not.toBeInTheDocument();
});
