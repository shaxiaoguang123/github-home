import {
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  Link,
  MemoryRouter,
  Route,
  Routes,
  useLocation,
  useNavigate,
} from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  collectionBack,
  publicCollectionBack,
  safeCollection,
  useCollectionRoute,
  withReturnTo,
} from "../lib/collectionRoute";
import Notebooks from "../pages/Notebooks";
import { PublicDetail } from "../pages/Public";

const mocks = vi.hoisted(() => ({
  api: vi.fn(),
  put: vi.fn(),
  refresh: vi.fn(),
}));
vi.mock("../lib/api", async (original) => ({
  ...(await original<typeof import("../lib/api")>()),
  ...mocks,
}));

beforeEach(() => {
  vi.clearAllMocks();
  vi.spyOn(window, "scrollTo").mockImplementation(() => undefined);
  mocks.refresh.mockResolvedValue(undefined);
});
afterEach(() => vi.restoreAllMocks());

describe("shareable collection return URLs", () => {
  it("merges rapid filter changes before the router has committed the previous URL", () => {
    function RapidFilters() {
      const route = useCollectionRoute();
      const location = useLocation();
      const navigate = useNavigate();
      return (
        <>
          <button
            onClick={() => {
              route.change("q", "Collection regression");
              route.change("status", "draft");
              route.change("sort", "title");
            }}
          >
            连续筛选
          </button>
          <output aria-label="当前查询">{location.search}</output>
          <button onClick={() => navigate(-1)}>历史后退</button>
          <button onClick={() => route.change("status", "published")}>
            已发布
          </button>
        </>
      );
    }
    render(
      <MemoryRouter
        initialEntries={[
          "/workspace/content/note?q=Historical",
          "/workspace/content/note?page=3",
        ]}
      >
        <RapidFilters />
      </MemoryRouter>,
    );
    fireEvent.click(screen.getByRole("button", { name: "连续筛选" }));
    const search = new URLSearchParams(
      screen.getByLabelText("当前查询").textContent || "",
    );
    expect(search.get("q")).toBe("Collection regression");
    expect(search.get("status")).toBe("draft");
    expect(search.get("sort")).toBe("title");
    expect(search.has("page")).toBe(false);
    fireEvent.click(screen.getByRole("button", { name: "历史后退" }));
    fireEvent.click(screen.getByRole("button", { name: "已发布" }));
    const restored = new URLSearchParams(
      screen.getByLabelText("当前查询").textContent || "",
    );
    expect(restored.get("q")).toBe("Historical");
    expect(restored.get("status")).toBe("published");
    expect(restored.has("sort")).toBe(false);
  });
  it("preserves filters, position and selected item without browser state", () => {
    const collection =
      "/workspace/content/question?q=C%2B%2B&category_id=7&page=3&sort=title&item=42";
    const path = withReturnTo("/workspace/questions/42", collection);
    expect(
      collectionBack(null, "/fallback", path.slice(path.indexOf("?"))).to,
    ).toBe(collection);
    const editor = withReturnTo("/workspace/editor/42", collection);
    expect(
      collectionBack(null, "/fallback", editor.slice(editor.indexOf("?"))).to,
    ).toBe(collection);
  });

  it("rejects external, encoded-path and non-collection destinations and strips nesting", () => {
    for (const value of [
      "//evil.example",
      "https://evil.example",
      "/workspace/settings",
      "/workspace/content/question/../../login",
      "/workspace/%63ontent/question",
      "/workspace/content/question\\evil",
      "/workspace/content/question#fragment",
    ]) {
      expect(safeCollection(value)).toBeNull();
      expect(
        collectionBack(
          null,
          "/fallback",
          "?returnTo=" + encodeURIComponent(value),
        ).to,
      ).toBe("/fallback");
    }
    expect(
      safeCollection(
        "/workspace/notebooks?folder=4&returnTo=%2Fworkspace%2Ffavorites&q=Alpha",
      ),
    ).toBe("/workspace/notebooks?folder=4&q=Alpha");
    expect(
      publicCollectionBack("?returnTo=%2Fworkspace%2Fnotebooks", "/blog"),
    ).toBe("/blog");
    expect(
      publicCollectionBack("?returnTo=%2Fblog%3Fq%3DAlpha%26page%3D2", "/blog"),
    ).toBe("/blog?q=Alpha&page=2");
  });

  it("keeps notebook search and folder through a copied editor URL and return", async () => {
    mocks.api.mockResolvedValue({
      folders: [{ id: 7, name: "学习", parent_id: null, position: 0 }],
      notes: [
        {
          id: 11,
          folder_id: 7,
          title: "Alpha 笔记",
          favorite: false,
          position: 0,
          updated_at: "2026-12-08",
        },
        {
          id: 12,
          folder_id: 7,
          title: "Beta 笔记",
          favorite: false,
          position: 1,
          updated_at: "2026-12-08",
        },
      ],
      trash: [],
    });
    function EditorReturn() {
      const loc = useLocation();
      return (
        <Link {...collectionBack(null, "/workspace/notebooks", loc.search)}>
          返回文档
        </Link>
      );
    }
    const client = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });
    render(
      <QueryClientProvider client={client}>
        <MemoryRouter
          initialEntries={["/workspace/notebooks?folder=7&q=Alpha&sort=title"]}
        >
          <Routes>
            <Route path="/workspace/notebooks" element={<Notebooks />} />
            <Route path="/workspace/editor/:id" element={<EditorReturn />} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>,
    );
    const link = await screen.findByRole("link", { name: "Alpha 笔记" });
    expect(screen.getByRole("textbox", { name: "搜索文档标题" })).toHaveValue(
      "Alpha",
    );
    expect(
      screen.queryByRole("link", { name: "Beta 笔记" }),
    ).not.toBeInTheDocument();
    expect(link.getAttribute("href")).toContain("returnTo=");
    fireEvent.click(link);
    expect(screen.getByRole("link", { name: "返回文档" })).toHaveAttribute(
      "href",
      "/workspace/notebooks?folder=7&q=Alpha&sort=title&item=11",
    );
    fireEvent.click(screen.getByRole("link", { name: "返回文档" }));
    await waitFor(() =>
      expect(screen.getByRole("textbox", { name: "搜索文档标题" })).toHaveValue(
        "Alpha",
      ),
    );
    expect(screen.getByRole("link", { name: "Alpha 笔记" })).toHaveAttribute(
      "aria-current",
      "true",
    );
  });

  it("restores the public search from a directly opened detail link", async () => {
    const client = new QueryClient({
      defaultOptions: { queries: { retry: false, staleTime: Infinity } },
    });
    client.setQueryData(["public-detail", "11"], {
      id: 11,
      kind: "article",
      title: "Alpha 文章",
      body: "正文",
      tags: [],
      extra: {},
      updated_at: "2026-12-08",
    });
    render(
      <QueryClientProvider client={client}>
        <MemoryRouter
          initialEntries={["/blog/11?returnTo=%2Fblog%3Fq%3DAlpha%26page%3D2"]}
        >
          <Routes>
            <Route path="/blog/:id" element={<PublicDetail />} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>,
    );
    expect(
      await screen.findByRole("link", { name: "返回博客文章" }),
    ).toHaveAttribute("href", "/blog?q=Alpha&page=2");
  });

  it("bounds a large notebook directory while moving across page boundaries with complete order", async () => {
    mocks.api.mockResolvedValue({
      folders: [],
      notes: Array.from({ length: 101 }, (_, index) => ({
        id: index + 1,
        folder_id: null,
        title: `文档 ${String(index + 1).padStart(3, "0")}`,
        favorite: false,
        position: index,
        updated_at: "2026-12-08",
      })),
      trash: [],
    });
    mocks.put.mockResolvedValue({ ok: true });
    const client = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });
    const { container } = render(
      <QueryClientProvider client={client}>
        <MemoryRouter initialEntries={["/workspace/notebooks?page=2"]}>
          <Routes>
            <Route path="/workspace/notebooks" element={<Notebooks />} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>,
    );
    await screen.findByRole("link", { name: "文档 051" });
    expect(container.querySelectorAll(".v3-file")).toHaveLength(50);
    expect(
      screen.queryByRole("link", { name: "文档 050" }),
    ).not.toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: "文档 051" }).getAttribute("href"),
    ).toContain("page%3D2%26item%3D51");

    const firstRow = container.querySelector(
      "#notebook-item-51",
    )! as HTMLElement;
    fireEvent.click(within(firstRow).getByText("更多操作"));
    fireEvent.click(within(firstRow).getByRole("button", { name: "上移" }));
    await waitFor(() => expect(mocks.put).toHaveBeenCalledTimes(1));
    const expectedIds = Array.from({ length: 101 }, (_, index) => index + 1);
    [expectedIds[49], expectedIds[50]] = [expectedIds[50], expectedIds[49]];
    expect(mocks.put).toHaveBeenCalledWith("/v3/notebooks/order", {
      folders: false,
      parent_id: null,
      ids: expectedIds,
    });

    fireEvent.change(screen.getByRole("textbox", { name: "搜索文档标题" }), {
      target: { value: "101" },
    });
    expect(
      await screen.findByRole("link", { name: "文档 101" }),
    ).toBeInTheDocument();
    expect(container.querySelectorAll(".v3-file")).toHaveLength(1);
    expect(
      screen.queryByRole("navigation", { name: "文档分页" }),
    ).not.toBeInTheDocument();
  });
});
