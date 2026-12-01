export type ResearchStatus =
  | "draft"
  | "queued"
  | "running"
  | "paused"
  | "cancelled"
  | "budget_exceeded"
  | "failed"
  | "interrupted"
  | "completed"
  | "partial"
  | "notebook";
export const statusText: Record<ResearchStatus, string> = {
  draft: "计划草稿",
  queued: "等待执行",
  running: "研究中",
  paused: "已暂停",
  cancelled: "已取消",
  budget_exceeded: "预算已用完",
  failed: "执行失败",
  interrupted: "上次执行中断",
  completed: "报告已完成",
  partial: "部分结果",
  notebook: "资料笔记",
};
export const sourceText: Record<string, string> = {
  content: "本地资料",
  answer: "答案版本",
  excerpt: "手动摘录",
  review: "人工复习记录",
  official: "官方文档",
  crossref: "论文书目",
  web_snippet: "网页摘要",
};
export interface HistoryItem {
  id: number;
  question: string;
  status: ResearchStatus;
  parent_id: number | null;
  updated_at: string;
}
export interface Source {
  id: number;
  created_at: string;
  title: string;
  kind: string;
  body: string;
  locator: string;
  digest: string;
  offset: number;
  version_label: string;
  content_id: number | null;
}
export interface Finding {
  id: string;
  statement: string;
  source_id: number;
  relation: "supports" | "qualifies" | "contradicts";
  quote: string;
  start: number;
  end: number;
  digest: string;
  subquestion: string;
}
export interface Report {
  mode?: string;
  markdown?: string;
  sections?: { title: string; interpretation: string; finding_ids: string[] }[];
  findings?: Finding[];
  gaps?: string[];
  partial?: boolean;
}
export interface Run extends HistoryItem {
  version: number;
  plan: string[];
  sources: Source[];
  selected: number[];
  children: number[];
  note_id: number | null;
  report: Report;
  job: {
    id: number;
    status: ResearchStatus;
    progress_done: number;
    progress_total: number;
    calls: number;
    max_calls: number;
    tokens: number | null;
    token_budget: number;
    model: string;
    error_code: string;
  } | null;
}
export interface Candidate {
  kind: "content" | "answer";
  object_id: number;
  version_label: string;
  offset: number;
  digest: string;
  text: string;
  title: string;
}
export interface RunList {
  items: HistoryItem[];
  official_hosts: string[];
  web_search_available: boolean;
}
export interface Preview {
  model: string;
  model_id: string;
  provider: string;
  endpoint: string;
  question: string;
  plan: string[];
  sources: { id: number; title: string; text: string }[];
  source_count: number;
  characters: number;
  token_budget: number;
  max_calls: number;
  approved_hash: string;
  prompt_version_id: number;
}
export interface LogRow {
  id: number;
  kind: string;
  details: Record<string, unknown>;
  created_at: string;
}

export type ResearchAction = (fn: () => Promise<unknown>) => Promise<void>;
