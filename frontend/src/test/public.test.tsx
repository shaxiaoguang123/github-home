import { render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import * as Tooltip from "@radix-ui/react-tooltip";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { describe, it, expect } from "vitest";
import { PublicDetail } from "../pages/Public";
describe("public article navigation", () => {
  it("uses server-provided eligible neighbors even when they are not in the recommendation list", async () => {
    const client = new QueryClient({
      defaultOptions: { queries: { retry: false, staleTime: Infinity } },
    });
    client.setQueryData(["public-detail", "300"], {
      id: 300,
      kind: "article",
      title: "较早的一篇公开文章",
      body: "原创正文",
      tags: [],
      extra: {},
      updated_at: "2026-11-20T12:00:00Z",
      previous: { id: 10, title: "上一篇允许公开的文章" },
      next: { id: 500, title: "下一篇允许公开的文章" },
      related: [{ id: 20, kind: "note", title: "同类知识推荐" }],
    });
    render(
      <QueryClientProvider client={client}>
        <Tooltip.Provider>
          <MemoryRouter initialEntries={["/blog/300"]}>
            <Routes>
              <Route path="/blog/:id" element={<PublicDetail />} />
            </Routes>
          </MemoryRouter>
        </Tooltip.Provider>
      </QueryClientProvider>,
    );
    expect(
      await screen.findByRole("link", {
        name: "上一篇 · 上一篇允许公开的文章",
      }),
    ).toHaveAttribute("href", "/blog/10");
    expect(
      screen.getByRole("link", { name: "下一篇 · 下一篇允许公开的文章" }),
    ).toHaveAttribute("href", "/blog/500");
    expect(screen.getByRole("link", { name: "同类知识推荐" })).toHaveAttribute(
      "href",
      "/notes/20",
    );
  });
});
