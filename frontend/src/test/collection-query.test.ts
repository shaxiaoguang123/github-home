import { QueryClient } from "@tanstack/react-query";
import { expect, it } from "vitest";
import { collectionBack, parseCollectionRoute } from "../lib/collectionRoute";
import { invalidateContent, invalidatePersonal } from "../lib/contentApi";

it("updates projections without refetching unrelated private administration", async () => {
  const client = new QueryClient();
  const keys = [
    "content",
    "content-detail",
    "search",
    "public-content",
    "settings",
    "auth",
    "models",
    "knowledge-links",
  ];
  for (const key of keys) client.setQueryData([key, 1], { id: 1 });
  const invalid = () =>
    keys.filter((key) => client.getQueryState([key, 1])?.isInvalidated);
  await invalidatePersonal(client);
  expect(invalid()).toEqual(["content", "content-detail"]);
  await invalidateContent(client);
  expect(invalid()).toEqual([
    "content",
    "content-detail",
    "search",
    "public-content",
    "knowledge-links",
  ]);
  client.clear();
});

it("only restores a workspace collection from editor history state", () => {
  const allowed = {
    collection: "/workspace/content/question?q=cache&page=2",
    collectionKey: "k",
  };
  expect(collectionBack(allowed, "/fallback")).toEqual({
    to: allowed.collection,
    state: { collectionKey: "k" },
  });
  for (const collection of [
    "//external.invalid",
    "/workspace/settings",
    "/workspace/favorites/../../login",
  ]) {
    expect(collectionBack({ collection }, "/fallback")).toEqual({
      to: "/fallback",
    });
  }
});

it("degrades malformed filter links to API-safe values", () => {
  const values = new URLSearchParams({
    page: "-2",
    category_id: "3e8",
    mastery: "4",
    frequency: "0",
    sort: "n/a",
    status: "n/a",
    q: "词".repeat(250),
  });
  expect(parseCollectionRoute(values)).toMatchObject({
    page: 1,
    category: null,
    mastery: "",
    frequency: "",
    sort: "updated_at",
    status: "",
    q: "词".repeat(200),
  });
  expect(
    parseCollectionRoute(
      new URLSearchParams("mastery=0&page=3&deleted=true&item=42"),
    ),
  ).toMatchObject({ mastery: "0", page: 3, trash: true, item: 42 });
});
