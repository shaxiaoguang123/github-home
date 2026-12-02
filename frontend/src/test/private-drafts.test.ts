import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "../lib/api";
import {
  beginDraftSession,
  clearDraft,
  endDraftSession,
  hasPrivateDrafts,
  privateSearchKey,
  readDraft,
  writeDraft,
} from "../lib/privateDrafts";
afterEach(() => {
  endDraftSession(false);
  vi.useRealTimers();
  vi.restoreAllMocks();
  sessionStorage.clear();
});
describe("tab draft privacy and lifetime", () => {
  it("isolates distinct authenticated sessions and clears a terminated session", () => {
    expect(writeDraft("new:note", "private")).toBe(false);
    beginDraftSession("session-a");
    writeDraft("new:note", "private");
    expect(readDraft("new:note")).toBe("private");
    beginDraftSession("session-b");
    expect(readDraft("new:note")).toBeNull();
    expect(hasPrivateDrafts()).toBe(false);
    writeDraft("new:note", "other");
    clearDraft("new:note");
    expect(hasPrivateDrafts()).toBe(false);
    writeDraft("new:note", "other");
    window.dispatchEvent(
      new StorageEvent("storage", {
        key: "margin:drafts-revoked",
        newValue: "session-b",
      }),
    );
    expect(readDraft("new:note")).toBeNull();
    expect(sessionStorage.length).toBe(0);
  });
  it("does not recover expired or malformed records", () => {
    vi.useFakeTimers();
    beginDraftSession("current");
    writeDraft("note:5", { title: "draft" });
    vi.setSystemTime(Date.now() + 8 * 60 * 60 * 1000 + 1);
    expect(readDraft("note:5")).toBeNull();
    sessionStorage.setItem("margin:draft:current:note:5", "{");
    expect(readDraft("note:5")).toBeNull();
  });
  it("cleans browser recovery after a cold 401, and preserves a later login from an old 401", async () => {
    sessionStorage.setItem("margin:draft:old:new:note", "uncleared");
    sessionStorage.setItem("margin-search-private:old", "private title");
    const network = vi.spyOn(globalThis, "fetch");
    network.mockResolvedValueOnce(new Response("{}", { status: 401 }));
    await expect(api("/auth/me")).rejects.toMatchObject({ status: 401 });
    expect(sessionStorage.length).toBe(0);
    beginDraftSession("old");
    let respond!: (r: Response) => void;
    network.mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          respond = resolve;
        }),
    );
    const late = api("/content/1");
    beginDraftSession("current");
    sessionStorage.setItem(privateSearchKey(), "current history");
    writeDraft("note", "current text");
    respond(new Response("{}", { status: 401 }));
    await expect(late).rejects.toMatchObject({ status: 401 });
    expect(readDraft("note")).toBe("current text");
    expect(sessionStorage.getItem(privateSearchKey())).toBe("current history");
    endDraftSession();
    expect(sessionStorage.length).toBe(0);
  });
});
