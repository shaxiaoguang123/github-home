import { afterEach, describe, expect, it, vi } from "vitest";
import {
  beginDraftSession,
  clearDraft,
  endDraftSession,
  hasPrivateDrafts,
  readDraft,
  writeDraft,
} from "../lib/privateDrafts";
afterEach(() => {
  endDraftSession(false);
  vi.useRealTimers();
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
});
