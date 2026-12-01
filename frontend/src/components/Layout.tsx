import { useEffect, useState, useRef } from "react";
import {
  Outlet,
  Link,
  NavLink,
  useLocation,
  useNavigate,
  Navigate,
} from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { AnimatePresence, motion } from "motion/react";
import {
  BookOpen,
  LayoutDashboard,
  SquareCheck,
  Layers,
  RotateCcw,
  Code2,
  MessagesSquare,
  CalendarDays,
  ChartNoAxesCombined,
  Upload,
  Settings,
  Search,
  Sun,
  Moon,
  Menu,
  X,
  PanelLeftClose,
  PanelLeftOpen,
  LogOut,
  Globe,
  FolderOpen,
  ChevronDown,
  Library,
  Heart,
  TriangleAlert,
  Target,
  Files,
  Timer,
  Command,
  UserRound,
  Link2,
} from "lucide-react";
import * as DialogPrimitive from "@radix-ui/react-dialog";
import { markdownExcerpt } from "../lib/markdownExcerpt";
import { publicPaths, type Content } from "../lib/types";
import { api, post, queryClient } from "../lib/api";
import { useAuth } from "../lib/hooks";
import { useUI, errorToast } from "../lib/store";
import type { Settings as SiteSettings } from "../lib/types";
import { hasUnsavedInputs } from "./DraftNavigation";
import { hasPrivateDrafts } from "../lib/privateDrafts";
import { Button, IconButton, Loading, ErrorState, cn } from "./ui";
import { ScrollProgress } from "./motion";
import { resolvedNavigation } from "../lib/navigation";
function NavigationIcon({ name }: { name?: string }) {
  const icons: Record<string, typeof BookOpen> = {
    book: BookOpen,
    code: Code2,
    folder: FolderOpen,
    user: UserRound,
    link: Link2,
  };
  const Icon = icons[name || ""];
  return Icon ? (
    <Icon className="navigation-icon" size={15} aria-hidden="true" />
  ) : null;
}
export function Brand() {
  const { data } = useQuery<SiteSettings>({
    queryKey: ["public-settings"],
    queryFn: () => api("/public/settings"),
  });
  return (
    <span className="brand" title={data?.site_name || "页间"}>
      {data?.logo?.startsWith("/api/files/") ? (
        <img className="brand-logo" src={data.logo} alt="" />
      ) : (
        <span className="brand-mark">
          <span />
          <span />
        </span>
      )}
      <span>
        {data?.site_name || "页间"}
        <span className="brand-en">Margin</span>
      </span>
    </span>
  );
}
export function ThemeToggle() {
  const { theme, setTheme } = useUI();
  return (
    <IconButton
      label="切换深浅主题"
      onClick={() =>
        setTheme(
          document.documentElement.dataset.theme === "dark" ? "light" : "dark",
        )
      }
    >
      {theme === "dark" || document.documentElement.dataset.theme === "dark" ? (
        <Sun size={19} />
      ) : (
        <Moon size={19} />
      )}
    </IconButton>
  );
}
export function PublicLayout() {
  const [menu, setMenu] = useState(false),
    [hover, setHover] = useState("笔记与思考");
  const { setCommand, setMotion } = useUI();
  const loc = useLocation();
  const { data: settings } = useQuery<SiteSettings>({
    queryKey: ["public-settings"],
    queryFn: () => api("/public/settings"),
  });
  useEffect(() => setMenu(false), [loc.pathname]);
  useEffect(() => {
    if (!menu) return;
    const key = (event: KeyboardEvent) => {
      if (event.key === "Escape") setMenu(false);
    };
    const outside = (event: PointerEvent) => {
      if (
        event.target instanceof Element &&
        !event.target.closest(".mega-menu, .public-header")
      )
        setMenu(false);
    };
    document.addEventListener("keydown", key);
    document.addEventListener("pointerdown", outside);
    return () => {
      document.removeEventListener("keydown", key);
      document.removeEventListener("pointerdown", outside);
    };
  }, [menu]);
  useEffect(() => {
    if (settings?.motion) setMotion(settings.motion);
    if (settings?.timezone) useUI.getState().setTimezone(settings.timezone);
    if (settings?.accent_color)
      document.documentElement.style.setProperty(
        "--custom-accent-light",
        settings.accent_color,
      );
    if (settings?.density)
      document.documentElement.dataset.density = settings.density;
    if (settings?.font) document.documentElement.dataset.font = settings.font;
    if (settings?.accent_color) {
      const hex = settings.accent_color.replace("#", "");
      const channel = (v: number) => {
        v /= 255;
        return v <= 0.04045 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4);
      };
      const lum =
        0.2126 * channel(parseInt(hex.slice(0, 2), 16)) +
        0.7152 * channel(parseInt(hex.slice(2, 4), 16)) +
        0.0722 * channel(parseInt(hex.slice(4, 6), 16));
      document.documentElement.style.setProperty(
        "--button-ink-light",
        lum > 0.179 ? "#102a1b" : "#ffffff",
      );
    }
    if (settings?.theme && !localStorage.getItem("margin-theme")) {
      useUI.getState().setTheme(settings.theme as any);
    }
    if (settings?.favicon?.startsWith("/api/files/")) {
      let link = document.querySelector<HTMLLinkElement>("link[rel=icon]");
      if (!link) {
        link = document.createElement("link");
        link.rel = "icon";
        document.head.appendChild(link);
      }
      link.href = settings.favicon;
    }
  }, [settings, setMotion]);
  const publicId = loc.pathname.match(
    /^\/(?:content|projects|blog|notes|knowledge|algorithms|interviews|pages)\/(\d+)\/?$/,
  )?.[1];
  const publicItem = useQuery<Content>({
    queryKey: ["public-detail", publicId],
    queryFn: () => api("/public/content/" + publicId),
    enabled: !!publicId,
    refetchOnMount: "always",
  });
  const item =
    publicId && publicItem.isSuccess && !publicItem.isFetching
      ? publicItem.data
      : null;
  useEffect(() => {
    const title = settings?.site_name || "页间 · Margin";
    const summary =
      settings?.description || "页间 Margin · 记录知识，让每一次学习留下回响。";
    document.title = item ? item.title + " · " + title : title;
    const meta = document.querySelector("meta[name=description]");
    meta?.setAttribute(
      "content",
      item ? markdownExcerpt(item.body, 160) || item.title : summary,
    );
    let link: HTMLLinkElement | undefined;
    if (item) {
      link = document.createElement("link");
      link.rel = "canonical";
      link.href = new URL(
        "/" + publicPaths[item.kind] + "/" + item.id,
        window.location.origin,
      ).href;
      document.head.appendChild(link);
    }
    return () => {
      link?.remove();
      document.title = title;
      meta?.setAttribute("content", summary);
    };
  }, [item, settings?.site_name, settings?.description]);
  const links = resolvedNavigation(settings).filter(
    (entry) => entry.key !== "home",
  );
  return (
    <div className="public-shell">
      <ScrollProgress />
      <a className="skip-link" href="#main">
        跳转到正文
      </a>
      <header className="public-header">
        <Link to="/" aria-label="页间首页">
          <Brand />
        </Link>
        <nav className="public-nav">
          {links.slice(0, 4).map((l) =>
            /^https?:/.test(l.url) ? (
              <a
                key={l.key}
                href={l.url}
                target="_blank"
                rel="noopener noreferrer"
              >
                <NavigationIcon name={l.icon} />
                {l.label}
              </a>
            ) : (
              <NavLink key={l.key} to={l.url}>
                <NavigationIcon name={l.icon} />
                {l.label}
              </NavLink>
            ),
          )}
          <button
            onClick={() => setMenu(!menu)}
            aria-expanded={menu}
            aria-controls="explore-menu"
          >
            探索 <ChevronDown size={14} />
          </button>
        </nav>
        <div className="header-tools">
          <IconButton label="搜索" onClick={() => setCommand(true)}>
            <Search size={19} />
          </IconButton>
          <ThemeToggle />
          <Button
            asChild
            variant="secondary"
            size="sm"
            className="workspace-link"
          >
            <Link to="/workspace">学习工作台</Link>
          </Button>
          <IconButton
            label={menu ? "关闭菜单" : "展开菜单"}
            className="mobile-menu-button"
            aria-expanded={menu}
            aria-controls="explore-menu"
            onClick={() => setMenu(!menu)}
          >
            {menu ? <X size={20} /> : <Menu size={20} />}
          </IconButton>
        </div>
      </header>
      <AnimatePresence>
        {menu && (
          <motion.div
            id="explore-menu"
            className="mega-menu"
            initial={{ opacity: 0, y: -12 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -8 }}
          >
            <div className="mega-intro">
              <span className="eyebrow">EXPLORE THE MARGINS</span>
              <h2>{hover}</h2>
              <p>
                在知识的页间，
                <br />
                记录每一次新的理解。
              </p>
            </div>
            <div className="mega-links">
              {links.map((l) => (
                <Link
                  key={l.key}
                  to={l.url}
                  target={/^https?:/.test(l.url) ? "_blank" : undefined}
                  rel={
                    /^https?:/.test(l.url) ? "noopener noreferrer" : undefined
                  }
                  onMouseEnter={() => setHover(l.label)}
                  onFocus={() => setHover(l.label)}
                >
                  <span>
                    <NavigationIcon name={l.icon} />
                    {l.label}
                  </span>
                  <small>{l.description}</small>
                </Link>
              ))}
            </div>
          </motion.div>
        )}
      </AnimatePresence>
      <main id="main">
        <Outlet />
      </main>
      <footer className="public-footer">
        <Brand />
        <p>{settings?.footer || "Keep learning. Leave a trace."}</p>
        <div>
          {settings?.modules?.about !== false && <Link to="/about">关于</Link>}
          <Link to="/login">管理入口</Link>
          <span>© {new Date().getFullYear()}</span>
        </div>
      </footer>
    </div>
  );
}
const navigation = [
  {
    label: "学习空间",
    items: [
      {
        to: "/workspace",
        label: "工作台概览",
        icon: LayoutDashboard,
        end: true,
      },
      { to: "/workspace/tasks", label: "今日任务", icon: SquareCheck },
      {
        to: "/workspace/content/question",
        label: "八股知识库",
        icon: BookOpen,
      },
      { to: "/workspace/practice", label: "主动回忆", icon: Layers },
      { to: "/workspace/reviews", label: "间隔复习", icon: RotateCcw },
      { to: "/workspace/favorites", label: "收藏夹", icon: Heart },
      { to: "/workspace/wrong", label: "错题本", icon: TriangleAlert },
    ],
  },
  {
    label: "记录与计划",
    items: [
      { to: "/workspace/content/note", label: "技术笔记", icon: Library },
      { to: "/workspace/content/algorithm", label: "算法笔记", icon: Code2 },
      {
        to: "/workspace/content/interview",
        label: "面试总结",
        icon: MessagesSquare,
      },
      { to: "/workspace/plans", label: "学习计划", icon: Target },
      { to: "/workspace/calendar", label: "学习日历", icon: CalendarDays },
      {
        to: "/workspace/analytics",
        label: "学习统计",
        icon: ChartNoAxesCombined,
      },
      { to: "/workspace/study", label: "专注与复盘", icon: Timer },
    ],
  },
  {
    label: "内容与管理",
    items: [
      { to: "/workspace/research", label: "研究工作台", icon: Library },
      { to: "/workspace/import", label: "资料导入", icon: Upload },
      { to: "/workspace/content/article", label: "博客文章", icon: Files },
      { to: "/workspace/content/project", label: "项目展示", icon: FolderOpen },
      { to: "/workspace/content/page", label: "自定义页面", icon: Files },
      { to: "/workspace/categories", label: "分类与标签", icon: Layers },
      { to: "/workspace/files", label: "文件与附件", icon: Files },
      { to: "/workspace/settings", label: "设置与管理", icon: Settings },
    ],
  },
];
export function WorkspaceLayout() {
  const { data: user, isLoading, isError, error, refetch } = useAuth();
  useEffect(() => {
    const reset = () => {
      queryClient.clear();
      void refetch();
    };
    window.addEventListener("margin:session-ended", reset);
    return () => window.removeEventListener("margin:session-ended", reset);
  }, [refetch]);
  const { data: appearance } = useQuery<SiteSettings>({
    queryKey: ["settings"],
    queryFn: () => api("/settings"),
    enabled: !!user,
  });
  useEffect(() => {
    if (!appearance) return;
    if (appearance.timezone) useUI.getState().setTimezone(appearance.timezone);
    if (appearance.motion) useUI.getState().setMotion(appearance.motion);
    if (appearance.density)
      document.documentElement.dataset.density = appearance.density;
    if (appearance.font)
      document.documentElement.dataset.font = appearance.font;
    if (appearance.accent_color)
      document.documentElement.style.setProperty(
        "--custom-accent-light",
        appearance.accent_color,
      );
  }, [appearance]);
  const { sidebar, setSidebar, focus, setFocus, setCommand } = useUI();
  const [mobileOpen, setMobileOpen] = useState(false);
  const drawerTrigger = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (!mobileOpen) return;
    const media = matchMedia("(max-width: 800px)");
    const size = () => {
      if (!media.matches) setMobileOpen(false);
    };
    media.addEventListener("change", size);
    return () => media.removeEventListener("change", size);
  }, [mobileOpen]);
  const navigate = useNavigate(),
    loc = useLocation();
  useEffect(() => setMobileOpen(false), [loc.pathname]);
  if (isLoading) return <Loading />;
  if (!user && isError)
    return <ErrorState error={error} retry={() => void refetch()} />;
  if (!user)
    return <Navigate to="/login" replace state={{ from: loc.pathname }} />;
  async function logout() {
    try {
      if (
        (hasPrivateDrafts() || hasUnsavedInputs()) &&
        !window.confirm("退出将清除此标签页尚未保存的草稿。确定退出？")
      )
        return;
      await post("/auth/logout");
      queryClient.clear();
      navigate("/login");
    } catch (e) {
      errorToast(e);
    }
  }
  const sidebarPanel = (
    <aside
      id="workspace-sidebar"
      className={cn("sidebar", mobileOpen && "mobile-open")}
    >
      {mobileOpen && (
        <DialogPrimitive.Title className="sr-only">
          工作台导航
        </DialogPrimitive.Title>
      )}
      <div className="sidebar-brand">
        <Link to="/">
          <Brand />
        </Link>
        <IconButton
          label="收起侧栏"
          onClick={() =>
            mobileOpen ? setMobileOpen(false) : setSidebar(false)
          }
        >
          <PanelLeftClose size={17} />
        </IconButton>
      </div>
      <button
        className="sidebar-search"
        onClick={() => {
          setMobileOpen(false);
          setCommand(true);
        }}
      >
        <Search size={16} />
        <span>搜索任何内容</span>
        <kbd>⌘ K</kbd>
      </button>
      <nav>
        {navigation.map((group) => (
          <div className="nav-group" key={group.label}>
            <div className="nav-group-label">{group.label}</div>
            {group.items.map((item) => (
              <NavLink
                key={item.to}
                to={item.to}
                end={"end" in item && item.end}
              >
                <item.icon size={17} />
                <span>{item.label}</span>
              </NavLink>
            ))}
          </div>
        ))}
      </nav>
      <div className="sidebar-bottom">
        <Link to="/" className="guest-link">
          <Globe size={16} />
          <span>访问公开主页</span>
        </Link>
        <div className="sidebar-profile">
          <div className="avatar-initial">
            {(user.username || "M").slice(0, 1).toUpperCase()}
          </div>
          <div>
            <strong>{user.username}</strong>
            <small>个人学习空间</small>
          </div>
          <IconButton label="退出登录" onClick={() => void logout()}>
            <LogOut size={16} />
          </IconButton>
        </div>
      </div>
    </aside>
  );
  return (
    <div
      className={cn(
        "workspace",
        !sidebar && "sidebar-collapsed",
        focus && "workspace-focus",
      )}
    >
      <a className="skip-link" href="#workspace-main">
        跳转到正文
      </a>

      {mobileOpen ? (
        <DialogPrimitive.Root open onOpenChange={setMobileOpen}>
          <DialogPrimitive.Portal>
            <DialogPrimitive.Overlay className="sidebar-scrim" />
            <DialogPrimitive.Content
              asChild
              aria-describedby={undefined}
              onCloseAutoFocus={(event) => {
                event.preventDefault();
                if (!useUI.getState().command) drawerTrigger.current?.focus();
              }}
            >
              {sidebarPanel}
            </DialogPrimitive.Content>
          </DialogPrimitive.Portal>
        </DialogPrimitive.Root>
      ) : (
        sidebarPanel
      )}
      <div className="workspace-body">
        <header className="workspace-topbar">
          <div className="topbar-left">
            <IconButton
              label="展开侧栏"
              ref={drawerTrigger}
              aria-controls="workspace-sidebar"
              aria-expanded={
                mobileOpen ||
                (!!sidebar && !matchMedia("(max-width: 800px)").matches)
              }
              className="sidebar-toggle"
              onClick={() => {
                if (matchMedia("(max-width: 800px)").matches)
                  setMobileOpen(true);
                else setSidebar(!sidebar);
              }}
            >
              <PanelLeftOpen size={19} />
            </IconButton>
            <span>我的工作台</span>
            <span className="breadcrumb-slash">/</span>
            <span className="muted">
              {navigation
                .flatMap((g) => g.items)
                .find((i) => i.to === loc.pathname)?.label || "内容编辑"}
            </span>
          </div>
          <div className="topbar-right">
            <span className="local-badge">
              <span />
              本地空间
            </span>
            <IconButton label="全局搜索" onClick={() => setCommand(true)}>
              <Search size={18} />
            </IconButton>
            <ThemeToggle />
            {focus && (
              <Button
                variant="secondary"
                size="sm"
                onClick={() => setFocus(false)}
              >
                退出专注
              </Button>
            )}
          </div>
        </header>
        <main id="workspace-main" className="workspace-main">
          {isError && (
            <p role="alert">
              暂时无法验证会话，编辑内容已保留。{" "}
              <button onClick={() => void refetch()}>重试连接</button>
            </p>
          )}
          <motion.div
            key={loc.pathname}
            initial={{ opacity: 0, y: 5 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.18 }}
          >
            <Outlet />
          </motion.div>
        </main>
        <footer className="workspace-footer">
          <span>一点一滴，构建自己的知识体系。</span>
          <button onClick={() => setCommand(true)}>
            <Command size={12} /> K 快捷搜索
          </button>
        </footer>
      </div>
    </div>
  );
}
