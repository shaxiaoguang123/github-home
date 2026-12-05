export type Kind =
  | "article"
  | "note"
  | "question"
  | "algorithm"
  | "interview"
  | "project"
  | "page";
export interface Content {
  id: number;
  version: number;
  kind: Kind;
  title: string;
  body: string;
  answer?: string;
  oral_answer?: string;
  explanation?: string;
  followups?: string;
  code?: string;
  personal_notes?: string;
  pitfalls?: string;
  category_name?: string | null;
  category_id?: number | null;
  tags: string[];
  difficulty?: string;
  frequency?: number;
  source?: string;
  visibility: "private" | "public";
  status: "draft" | "published" | "archived";
  pinned?: boolean;
  sort_order?: number;
  extra: Record<string, any>;
  attachment_ids?: number[];
  favorite?: boolean;
  wrong?: boolean;
  mastery?: number;
  personal?: { favorite: boolean; wrong: boolean; mastery: number };
  review?: any;
  review_due?: string;
  review_suspended?: boolean;
  created_at: string;
  updated_at: string;
  deleted_at?: string | null;
  is_published_summary?: boolean;
  previous?: { id: number; title: string } | null;
  next?: { id: number; title: string } | null;
  related?: { id: number; kind: Kind; title: string }[];
}
export interface Category {
  aliases?: string[];
  id: number;
  name: string;
  parent_id: number | null;
  color: string;
  icon?: string;
  sort_order: number;
  count?: number;
  question_count?: number;
  mastered?: number;
}
export interface PageResult<T> {
  items: T[];
  total: number;
}
export interface Settings {
  site_name?: string;
  description?: string;
  nickname?: string;
  name?: string;
  hero_title?: string;
  hero_subtitle?: string;
  bio?: string;
  about?: string;
  avatar?: string;
  logo?: string;
  footer?: string;
  github?: string;
  contact?: string;
  skills?: string[];
  social_links?: { label: string; url: string }[];
  modules?: Record<string, any>;
  home_modules?: string[];
  nav_order?: string[];
  theme?: string;
  accent_color?: string;
  motion?: "low" | "standard" | "enhanced";
  density?: string;
  font?: string;
  navigation?: {
    key: string;
    label: string;
    url: string;
    description?: string;
    icon?: string;
    module?: string;
    enabled?: boolean;
  }[];
  page_titles?: Record<string, string>;
  dashboard_modules?: string[];
  dashboard_sizes?: Record<string, "normal" | "wide">;
  dashboard_range?: number;
  timezone?: string;
  [key: string]: any;
}
export const kindModules: Record<Kind, string> = {
  article: "articles",
  note: "notes",
  project: "projects",
  question: "questions",
  algorithm: "algorithms",
  interview: "interviews",
  page: "pages",
};
export const kindLabels: Record<Kind, string> = {
  article: "博客文章",
  note: "技术笔记",
  question: "八股知识",
  algorithm: "算法笔记",
  interview: "面试总结",
  project: "项目展示",
  page: "自定义页面",
};
export const publicPaths: Record<Kind, string> = {
  article: "blog",
  note: "notes",
  question: "knowledge",
  algorithm: "algorithms",
  interview: "interviews",
  project: "projects",
  page: "pages",
};
export const difficultyLabels: Record<string, string> = {
  easy: "基础",
  medium: "进阶",
  hard: "深入",
};
export const masteryLabels = ["尚未掌握", "正在学习", "基本掌握", "熟练掌握"];
