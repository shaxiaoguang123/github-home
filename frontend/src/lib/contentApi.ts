import type { QueryClient, QueryFunctionContext } from "@tanstack/react-query";
import type { Content, Kind, PageResult } from "./types";
import type { components } from "./content-contract";
import { api, params, patch } from "./api";

export interface CollectionFilters {
  kind: Kind;
  q: string;
  category_id: number | null;
  difficulty: string;
  mastery: string;
  frequency: string;
  tag: string;
  status: string;
  visibility: string;
  sort: string;
  page: number;
  page_size: number;
  favorite?: boolean;
  wrong?: boolean;
  question_state?: string;
  deleted: boolean;
}
export function collectionQuery(filters: CollectionFilters) {
  return {
    queryKey: ["content", filters],
    queryFn: ({ signal }: QueryFunctionContext) =>
      api<PageResult<Content>>(
        "/content?" + params({ ...filters, view: "summary" }),
        { signal },
      ),
  };
}
export function contentQuery(id: string | undefined) {
  return {
    queryKey: ["content-detail", id],
    queryFn: ({ signal }: QueryFunctionContext) =>
      api<Content>("/content/" + id, { signal }),
    enabled: !!id,
  };
}
// Server projections affected by content writes. Unrelated settings, models
// and private search history have independent lifecycles.
const contentViews = new Set([
  "content",
  "overview",
  "notebooks",
  "question",
  "article-index",
  "content-detail",
  "related-content",
  "revisions",
  "search",
  "reviews",
  "practice",
  "categories",
  "tags",
  "analytics",
  "public-analytics",
  "dashboard-interviews",
  "home-content",
  "public-content",
  "public-detail",
  "plan-content-options",
  "review-target-question",
  "answer-project-options",
  "practice-projects",
  "dossier-projects",
  "link-candidates",
  "knowledge-links",
  "files",
  "publication-check",
  "audit",
  "project-links",
  "answer-library",
]);
export function invalidateContent(client: QueryClient) {
  return client.invalidateQueries({
    predicate: (q) =>
      contentViews.has(String(q.queryKey[0])) ||
      (q.queryKey[0] === "research" && q.queryKey[1] === "library"),
  });
}
const personalViews = new Set([
  "content",
  "overview",
  "notebooks",
  "question",
  "article-index",
  "content-detail",
  "reviews",
  "analytics",
  "public-analytics",
  "related-content",
  "practice",
  "categories",
  "project-links",
]);
export function invalidatePersonal(client: QueryClient) {
  return client.invalidateQueries({
    predicate: (q) => personalViews.has(String(q.queryKey[0])),
  });
}

export type ContentInput = components["schemas"]["ContentIn"];
export type SearchResult = components["schemas"]["SearchResult"];
export function createEditorContent(body: ContentInput, draftId: string) {
  return api<Content>("/content", {
    method: "POST",
    headers: { "X-Margin-Draft-Id": draftId },
    body: JSON.stringify(body),
  });
}
export function patchEditorContent(
  id: number | string,
  body: components["schemas"]["ContentPatch"] & { version: number },
) {
  return patch<Content>("/content/" + id, body);
}
