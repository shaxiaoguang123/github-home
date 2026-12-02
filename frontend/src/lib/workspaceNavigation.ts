import {
  BookOpen,
  Cable,
  CalendarDays,
  ChartNoAxesCombined,
  Code2,
  Files,
  FolderOpen,
  Heart,
  Layers,
  LayoutDashboard,
  Library,
  ListChecks,
  MessagesSquare,
  Microscope,
  NotebookPen,
  RotateCcw,
  Settings,
  Target,
  Timer,
  TriangleAlert,
  Upload,
  type LucideIcon,
} from "lucide-react";

interface Destination {
  to: string;
  label: string;
  icon: LucideIcon;
  keywords?: string;
}
interface Section {
  label: string;
  primary: Destination[];
  more: Destination[];
}
export const overview: Destination = {
  to: "/workspace",
  label: "工作台概览",
  icon: LayoutDashboard,
};
export const workspaceSections: Section[] = [
  {
    label: "个人题库",
    primary: [
      {
        to: "/workspace/content/question",
        label: "全部题目",
        icon: BookOpen,
        keywords: "题库 八股 question bank",
      },
      {
        to: "/workspace/import",
        label: "资料导入",
        icon: Upload,
        keywords: "上传 PDF 图片 扫描 OCR 校对",
      },
      {
        to: "/workspace/practice",
        label: "主动回忆",
        icon: Layers,
        keywords: "练习 面试训练",
      },
      {
        to: "/workspace/reviews",
        label: "间隔复习",
        icon: RotateCcw,
        keywords: "FSRS 到期",
      },
      { to: "/workspace/wrong", label: "错题本", icon: TriangleAlert },
    ],
    more: [
      { to: "/workspace/favorites", label: "收藏夹", icon: Heart },
      { to: "/workspace/content/algorithm", label: "算法笔记", icon: Code2 },
      {
        to: "/workspace/content/interview",
        label: "面试复盘",
        icon: MessagesSquare,
        keywords: "面试总结",
      },
    ],
  },
  {
    label: "知识笔记",
    primary: [
      { to: "/workspace/content/note", label: "技术笔记", icon: NotebookPen },
    ],
    more: [
      { to: "/workspace/content/article", label: "博客文章", icon: Files },
      {
        to: "/workspace/content/project",
        label: "项目档案",
        icon: FolderOpen,
        keywords: "项目展示",
      },
      { to: "/workspace/content/page", label: "自定义页面", icon: Files },
    ],
  },
  {
    label: "AI 研究与学习",
    primary: [
      {
        to: "/workspace/research",
        label: "研究工作台",
        icon: Microscope,
        keywords: "证据 来源 报告 research evidence",
      },
      { to: "/workspace/plans", label: "学习计划", icon: Target },
      { to: "/workspace/models", label: "模型服务", icon: Cable, keywords: "AI API Key Base URL 模型配置 提示词" },
    ],
    more: [
      { to: "/workspace/tasks", label: "今日任务", icon: ListChecks },
      { to: "/workspace/calendar", label: "学习日历", icon: CalendarDays },
      {
        to: "/workspace/analytics",
        label: "学习统计",
        icon: ChartNoAxesCombined,
      },
      { to: "/workspace/study", label: "专注与复盘", icon: Timer },
    ],
  },
];
export const workspaceTools: Destination[] = [
  { to: "/workspace/categories", label: "分类与标签", icon: Library },
  { to: "/workspace/files", label: "文件与附件", icon: Files },
  {
    to: "/workspace/settings",
    label: "设置与管理",
    icon: Settings,
    keywords: "网站与公开设置 隐私 privacy theme",
  },
];
export const workspaceDestinations = [
  overview,
  ...workspaceSections.flatMap((section) => [
    ...section.primary,
    ...section.more,
  ]),
  ...workspaceTools,
];
