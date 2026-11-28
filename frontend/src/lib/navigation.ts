import type { Settings } from "./types";
import { safeUrl } from "./hooks";
export const defaultNavigation = [
  {
    key: "home",
    label: "首页",
    url: "/",
    description: "记录知识，让成长可见。",
  },
  {
    key: "projects",
    label: "项目",
    url: "/projects",
    description: "从想法到实现，留下实践的过程。",
  },
  {
    key: "articles",
    label: "博客",
    url: "/blog",
    description: "用文字整理思考，分享新的理解。",
  },
  {
    key: "notes",
    label: "知识库",
    url: "/notes",
    description: "把零散的知识连接成体系。",
  },
  {
    key: "questions",
    label: "面试知识",
    url: "/knowledge",
    description: "从理解原理，到清楚地表达。",
  },
  {
    key: "algorithms",
    label: "算法笔记",
    url: "/algorithms",
    description: "记录解题思路、边界与感悟。",
  },
  {
    key: "interviews",
    label: "面试总结",
    url: "/interviews",
    description: "回看每一场对话中的收获。",
  },
  {
    key: "plans",
    label: "学习路线",
    url: "/plans",
    description: "从长期方向，走到每天的小步骤。",
  },
  {
    key: "analytics",
    label: "学习统计",
    url: "/analytics",
    description: "回看已经整理并公开的知识与作品。",
  },
  {
    key: "pages",
    label: "个人页面",
    url: "/pages",
    description: "为想分享的内容，留一张独立的页面。",
  },
  {
    key: "about",
    label: "关于",
    url: "/about",
    description: "正在学习的事，与持续好奇的方向。",
  },
];
export type NavigationEntry = {
  key: string;
  label: string;
  url: string;
  description?: string;
  icon?: string;
  module?: string;
  enabled?: boolean;
};
export function resolvedNavigation(settings?: Settings): NavigationEntry[] {
  const overrides: Array<NavigationEntry> = Array.isArray(settings?.navigation)
    ? settings!.navigation
    : [];
  const entries = [
    ...defaultNavigation.map((item) => ({
      ...item,
      ...overrides.find((n) => n.key === item.key),
    })),
    ...overrides.filter(
      (item) => !defaultNavigation.some((d) => d.key === item.key),
    ),
  ];
  return entries
    .filter(
      (item) =>
        item.enabled !== false &&
        settings?.modules?.[item.module || item.key] !== false &&
        safeUrl(item.url) &&
        /^(https?:\/\/|\/(?!\/))/.test(item.url) &&
        Boolean(item.label?.trim()) &&
        (!settings?.nav_order ||
          settings.nav_order.includes(item.key) ||
          !defaultNavigation.some((d) => d.key === item.key)),
    )
    .sort((a, b) => {
      const order = settings?.nav_order || defaultNavigation.map((d) => d.key);
      return (
        (order.includes(a.key)
          ? order.indexOf(a.key)
          : 100 + overrides.findIndex((n) => n.key === a.key)) -
        (order.includes(b.key)
          ? order.indexOf(b.key)
          : 100 + overrides.findIndex((n) => n.key === b.key))
      );
    });
}
