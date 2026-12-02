import type { PropsWithChildren } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { expect, it, vi } from "vitest";
import * as navigation from "../components/DraftNavigation";
import {
  beginDraftSession,
  endDraftSession,
  readDraft,
} from "../lib/privateDrafts";
import { useContentDraft } from "../lib/useContentDraft";

it("does not resurrect a discarded draft while its editor is waiting to unmount", () => {
  vi.useFakeTimers();
  beginDraftSession("draft-discard");
  const guard = vi.spyOn(navigation, "useDraftGuard");
  const client = new QueryClient();
  const { result, unmount } = renderHook(
    () =>
      useContentDraft(undefined, {
        kind: "note",
        title: "",
        body: "",
        answer: "",
        oral_answer: "",
        explanation: "",
        followups: "",
        code: "",
        personal_notes: "",
        pitfalls: "",
        category_id: null,
        tags: [],
        difficulty: "easy",
        frequency: 3,
        source: "",
        visibility: "private",
        status: "draft",
        pinned: false,
        sort_order: 0,
        extra: {},
        attachment_ids: [],
      }),
    {
      wrapper: ({ children }: PropsWithChildren) => (
        <QueryClientProvider client={client}>
          <MemoryRouter>{children}</MemoryRouter>
        </QueryClientProvider>
      ),
    },
  );
  try {
    act(() => result.current.change("title", "First edit"));
    act(() => vi.advanceTimersByTime(300));
    expect(readDraft("new:note")).toMatchObject({
      draft: { title: "First edit" },
    });

    act(() => result.current.change("title", "Discarded edit"));
    act(() => guard.mock.lastCall![0].discard());
    expect(readDraft("new:note")).toBeNull();
    act(() => vi.advanceTimersByTime(300));
    expect(readDraft("new:note")).toBeNull();
  } finally {
    unmount();
    client.clear();
    endDraftSession(false);
    vi.useRealTimers();
  }
});
