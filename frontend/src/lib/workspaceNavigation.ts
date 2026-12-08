import {
  BookOpen,
  Cable,
  CalendarDays,
  ChartNoAxesCombined,
  Files,
  FolderOpen,
  Heart,
  Layers,
  LayoutDashboard,
  Library,
  ListChecks,
  NotebookPen,
  RotateCcw,
  Settings,
  Target,
  Timer,
  TriangleAlert,
  Upload,
  Plus,
  MessagesSquare,
  type LucideIcon,
} from "lucide-react";
function link(path: string, label: string, icon: LucideIcon, keywords = "") {
  return { to: "/workspace" + path, label, icon, keywords };
}
export const overview = link("", "总览", LayoutDashboard);
export const workspaceSections = [
  {
    label: "笔记",
    items: [
      link("/notebooks", "我的文档", NotebookPen, "文件夹 技术笔记 算法笔记"),
      link("/saved-notes", "收藏笔记", Heart),
    ],
  },
  {
    label: "题库",
    items: [
      link("/content/question", "全部题目", BookOpen, "八股"),
      link("/categories", "分类与标签", Library),
      link("/favorites", "收藏题目", Heart),
      link("/wrong", "错题", TriangleAlert),
      link("/import", "导入中心", Upload, "资料导入 OCR PDF 校对"),
    ],
  },
  {
    label: "练习与复习",
    items: [
      link("/practice", "开始练习", Layers, "主动回忆 历史记录"),
      link("/reviews", "今日复习", RotateCcw, "间隔复习 FSRS"),
    ],
  },
  {
    label: "面试回顾",
    items: [
      link(
        "/content/interview",
        "面试记录",
        MessagesSquare,
        "面经 复盘 回答 薄弱点",
      ),
      link("/new/interview", "新建面试回顾", Plus),
    ],
  },
  {
    label: "项目",
    items: [
      link("/content/project", "我的项目", FolderOpen),
      link("/dossiers", "技术档案", Library),
      link("/new/project", "新建项目", Plus),
    ],
  },
  {
    label: "计划",
    items: [
      link("/plans", "我的计划", Target),
      link("/tasks", "今日任务", ListChecks),
      link("/calendar", "学习日历", CalendarDays),
      link("/study", "专注与复盘", Timer),
      link("/analytics", "学习统计", ChartNoAxesCombined),
    ],
  },
];
export const workspaceTools = [
  link("/content/article", "博客管理", Files),
  link("/files", "文件与附件", Files),
  link("/models", "模型服务", Cable, "AI API Key 提示词"),
  link("/settings", "设置", Settings, "公开 隐私 备份"),
];
export const workspaceDestinations = [
  overview,
  ...workspaceSections.flatMap((s) => s.items),
  ...workspaceTools,
  link("/content/page", "自定义页面", Files),
  link("/research", "历史研究归档", FolderOpen, "旧资料 归档 只读"),
];
