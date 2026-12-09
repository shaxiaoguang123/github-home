import { readDraft, clearDraft } from "../lib/privateDrafts";
import { useRecoverableChanges } from "../components/DraftNavigation";

import { useEffect, useRef, useState, type ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  Link,
  Navigate,
  useNavigate,
  useLocation,
  useSearchParams,
} from "react-router-dom";
import {
  Save,
  Plus,
  Upload,
  Download,
  Trash2,
  Edit3,
  ChevronUp,
  ChevronDown,
  Search,
  Shield,
  Globe,
  Lock,
  Folder,
  FileText,
  Image,
  Merge,
  Check,
  ExternalLink,
  Archive,
} from "lucide-react";
import {
  api,
  post,
  patch,
  del,
  upload,
  download,
  refresh,
  params,
  queryClient,
} from "../lib/api";
import { dateLabel, useDebounce } from "../lib/hooks";
import { toast, errorToast, useUI } from "../lib/store";
import type { Category, PageResult, Settings } from "../lib/types";
import {
  Button,
  IconButton,
  PageHead,
  Loading,
  ErrorState,
  Empty,
  Badge,
  Tabs,
  tabPanel,
  Field,
  Modal,
} from "../components/ui";
import { MarkdownEditor } from "../components/markdown/Editor";
import { ConfigurationExtras } from "../components/ConfigurationExtras";
import { DelimitedInput } from "../components/DelimitedInput";
import "./Admin.css";

type Dict = Record<string, any>;
const moduleLabels: Record<string, string> = {
  home: "个人首页",
  about: "关于我",
  projects: "项目展示",
  articles: "博客文章",
  notes: "技术笔记",
  questions: "八股知识库",
  algorithms: "算法笔记",
  interviews: "面试经验",
  plans: "学习路线",
  analytics: "学习统计",
  pages: "自定义页面",
};
function Section({
  title,
  description,
  children,
}: {
  title: string;
  description?: string;
  children: ReactNode;
}) {
  return (
    <section className="settings-section">
      <div className="settings-section-title">
        <h2>{title}</h2>
        {description && <p>{description}</p>}
      </div>
      <div className="settings-section-body">{children}</div>
    </section>
  );
}
function OrderedChoices({
  value,
  choices,
  onChange,
  label,
}: {
  value: string[];
  choices: Record<string, string>;
  onChange: (v: string[]) => void;
  label: string;
}) {
  const all = [
    ...value,
    ...Object.keys(choices).filter((k) => !value.includes(k)),
  ];
  function move(index: number, delta: number) {
    const next = [...value];
    [next[index], next[index + delta]] = [next[index + delta], next[index]];
    onChange(next);
  }
  return (
    <div className="ordered-options" aria-label={label}>
      {all
        .filter((k) => choices[k])
        .map((k) => {
          const index = value.indexOf(k);
          return (
            <div className="ordered-option" key={k}>
              <label className="checkbox-field">
                <input
                  type="checkbox"
                  checked={index >= 0}
                  onChange={(e) =>
                    onChange(
                      e.target.checked
                        ? [...value, k]
                        : value.filter((v) => v !== k),
                    )
                  }
                />
                {choices[k]}
              </label>
              <div className="row-actions">
                {index >= 0 && (
                  <>
                    <IconButton
                      label={`上移${choices[k]}`}
                      disabled={index === 0}
                      onClick={() => move(index, -1)}
                    >
                      <ChevronUp size={15} />
                    </IconButton>
                    <IconButton
                      label={`下移${choices[k]}`}
                      disabled={index === value.length - 1}
                      onClick={() => move(index, 1)}
                    >
                      <ChevronDown size={15} />
                    </IconButton>
                  </>
                )}
              </div>
            </div>
          );
        })}
    </div>
  );
}

const settingsTabs = [
  { value: "site", label: "网站信息" },
  { value: "privacy", label: "公开权限" },
  { value: "appearance", label: "外观与导航" },
  { value: "review", label: "复习设置" },
  { value: "ai", label: "AI 与提示词" },

  { value: "account", label: "账号与安全" },
  { value: "backup", label: "备份恢复" },
  { value: "audit", label: "操作记录" },
];

export function SettingsPage() {
  const [search, setSearch] = useSearchParams();
  const tab =
    settingsTabs.find((item) => item.value === search.get("tab"))?.value ||
    "site";
  const setTab = (next: string) =>
    setSearch(next === "site" ? {} : { tab: next }, { replace: true });
  const query = useQuery<Settings>({
    queryKey: ["settings"],
    queryFn: () => api("/settings"),
  });
  const [draft, setDraft] = useState<Dict>({}),
    [dirty, setDirty] = useState(false),
    [busy, setBusy] = useState(false);
  const [account, setAccount] = useState({
      username: "",
      current_password: "",
      new_password: "",
    }),
    [accountBusy, setAccountBusy] = useState(false);
  const [restoreFile, setRestoreFile] = useState<File | null>(null),
    [validation, setValidation] = useState<Dict | null>(null),
    [confirmText, setConfirmText] = useState(""),
    [restoring, setRestoring] = useState(false),
    [backupBusy, setBackupBusy] = useState(false),
    [demoOpen, setDemoOpen] = useState(false);
  const [auditPage, setAuditPage] = useState(1);
  const nav = useNavigate();
  const initial = useRef(false);
  const backups = useQuery({
    queryKey: ["backups"],
    queryFn: () => api("/backup"),
    enabled: tab === "backup",
  });
  const auditQuery = useQuery({
    queryKey: ["audit", auditPage],
    queryFn: () => api(`/admin/audit?page=${auditPage}&page_size=30`),
    enabled: tab === "audit",
  });
  const latestSettings = useRef(draft);
  const baseSettings = useRef<Dict>({});
  const savingSettings = useRef(false);
  useEffect(() => {
    if (query.data && !initial.current) {
      baseSettings.current = query.data;
      const changes = readDraft<Dict>("settings");
      latestSettings.current = { ...query.data, ...changes };
      setDraft(latestSettings.current);
      setDirty(!!changes);
      initial.current = true;
    }
  }, [query.data]);
  function changesSince(base: Dict, now: Dict) {
    return Object.fromEntries(
      Object.entries(now).filter(([key, v]) => base[key] !== v),
    );
  }
  useRecoverableChanges(
    "settings",
    dirty ? changesSince(baseSettings.current, draft) : null,
    busy,
    save,
  );
  function change(key: string, value: any) {
    latestSettings.current = { ...latestSettings.current, [key]: value };
    setDraft(latestSettings.current);
    setDirty(true);
  }
  async function save() {
    if (savingSettings.current) return false;
    savingSettings.current = true;
    setBusy(true);
    const snapshot = latestSettings.current;
    try {
      const saved = await patch(
        "/settings",
        changesSince(baseSettings.current, snapshot),
      );
      queryClient.setQueryData(["settings"], saved);
      const newer = changesSince(snapshot, latestSettings.current);
      baseSettings.current = saved;
      latestSettings.current = { ...saved, ...newer };
      setDraft(latestSettings.current);
      const remains = Object.keys(newer).length > 0;
      setDirty(remains);
      if (!remains) clearDraft("settings");
      useUI.getState().setMotion(saved.motion || "standard");
      if (saved.theme) useUI.getState().setTheme(saved.theme);
      document.documentElement.style.setProperty(
        "--custom-accent-light",
        saved.accent_color || "#2F7A63",
      );
      await refresh(
        "settings",
        "public-settings",
        "public-content",
        "public-detail",
        "public-plans",
        "public-analytics",
        "home-content",
        "search",
        "analytics",
      );
      toast(remains ? "此前修改已保存，新输入仍待保存" : "设置已保存");
      return !remains;
    } catch (e) {
      errorToast(e);
      return false;
    } finally {
      savingSettings.current = false;
      setBusy(false);
    }
  }
  async function profileImage(key: string, file: File) {
    try {
      const a = await upload(file);
      await patch(`/files/${a.id}`, { is_public: true });
      change(key, a.url);
      toast("图片已准备好，保存设置后生效");
    } catch (e) {
      errorToast(e);
    }
  }
  async function changeAccount() {
    setAccountBusy(true);
    try {
      await patch(
        "/auth/account",
        Object.fromEntries(Object.entries(account).filter(([, v]) => v)),
      );
      setAccount({ username: "", current_password: "", new_password: "" });
      await queryClient.invalidateQueries({ queryKey: ["auth"] });
      toast("账号已更新，请重新登录");
      nav("/login");
    } catch (e) {
      errorToast(e);
    } finally {
      setAccountBusy(false);
    }
  }
  async function createBackup() {
    setBackupBusy(true);
    try {
      await post("/backup");
      await backups.refetch();
      toast("完整备份已生成");
    } catch (e) {
      errorToast(e);
    } finally {
      setBackupBusy(false);
    }
  }
  async function validateBackup() {
    if (!restoreFile) return;
    setBackupBusy(true);
    try {
      const f = new FormData();
      f.append("file", restoreFile);
      setValidation(await api("/backup/validate", { method: "POST", body: f }));
      toast("完整性校验通过");
    } catch (e) {
      setValidation(null);
      errorToast(e);
    } finally {
      setBackupBusy(false);
    }
  }
  async function restore() {
    if (!restoreFile || confirmText !== "RESTORE") return;
    setRestoring(true);
    try {
      const f = new FormData();
      f.append("file", restoreFile);
      f.append("confirm", "RESTORE");
      await api("/backup/restore", { method: "POST", body: f });
      queryClient.clear();
      toast("数据已恢复，当前数据的自动备份已保留");
      nav("/login");
    } catch (e) {
      errorToast(e);
    } finally {
      setRestoring(false);
    }
  }
  if (search.get("tab") === "dossiers")
    return <Navigate to="/workspace/dossiers" replace />;
  if (tab === "ai") return <Navigate to="/workspace/models" replace />;
  if (query.isLoading) return <Loading />;
  if (query.isError)
    return (
      <ErrorState error={query.error} retry={() => void query.refetch()} />
    );

  return (
    <>
      <PageHead
        title="设置与管理"
        actions={
          <>
            <Button asChild variant="secondary">
              <Link to="/" target="_blank">
                <ExternalLink size={15} />
                游客预览
              </Link>
            </Button>
            {["site", "privacy", "appearance", "review"].includes(tab) && (
              <Button onClick={() => void save()} busy={busy}>
                <Save size={16} />
                保存设置
              </Button>
            )}
          </>
        }
      />
      <p>
        <Link to="/workspace/research">历史研究归档</Link> ·{" "}
        <Link to="/workspace/files">文件与附件</Link> ·{" "}
        <Link to="/workspace/content/page">自定义页面</Link>
      </p>
      <Tabs
        group="settings"
        items={settingsTabs}
        value={tab}
        onChange={setTab}
      />
      <div {...tabPanel("settings", tab)} className="settings-content">
        {tab === "site" && (
          <>
            <Section
              title="个人与网站"
              description="介绍可以慢慢完善；未填写的履历不会被自动补全。"
            >
              <div className="form-row">
                <Field label="网站名称">
                  <input
                    value={draft.site_name || ""}
                    onChange={(e) => change("site_name", e.target.value)}
                    maxLength={120}
                  />
                </Field>
                <Field label="昵称与姓名">
                  <input
                    value={draft.nickname || ""}
                    onChange={(e) => change("nickname", e.target.value)}
                    maxLength={120}
                  />
                </Field>
              </div>
              <Field label="网站描述">
                <input
                  value={draft.description || ""}
                  onChange={(e) => change("description", e.target.value)}
                />
              </Field>
              <Field label="简短介绍">
                <textarea
                  value={draft.bio || ""}
                  rows={3}
                  onChange={(e) => change("bio", e.target.value)}
                />
              </Field>
              <Field label="首页标题">
                <textarea
                  value={draft.hero_title || ""}
                  rows={2}
                  onChange={(e) => change("hero_title", e.target.value)}
                />
              </Field>
              <Field label="首页副标题">
                <textarea
                  value={draft.hero_subtitle || ""}
                  rows={2}
                  onChange={(e) => change("hero_subtitle", e.target.value)}
                />
              </Field>
              <div className="profile-upload-grid">
                {[
                  ["avatar", "头像"],
                  ["logo", "Logo"],
                  ["favicon", "Favicon"],
                ].map(([key, label]) => (
                  <div className="profile-upload" key={key}>
                    {draft[key]?.startsWith("/api/") ? (
                      <img src={draft[key]} alt={label} />
                    ) : (
                      <div className="profile-placeholder">
                        <Image size={24} />
                      </div>
                    )}
                    <Field label={`${label}文件`}>
                      <input
                        type="file"
                        accept="image/png,image/jpeg,image/webp"
                        onChange={(e) =>
                          e.target.files?.[0] &&
                          void profileImage(key, e.target.files[0])
                        }
                      />
                    </Field>
                    {draft[key] && (
                      <Button
                        size="sm"
                        variant="ghost"
                        onClick={() => change(key, "")}
                      >
                        移除{label}
                      </Button>
                    )}
                  </div>
                ))}
              </div>
            </Section>
            <Section
              title="关于我"
              description="支持标题、列表、链接和其他 Markdown 排版。"
            >
              <MarkdownEditor
                value={draft.about || ""}
                onChange={(v) => change("about", v)}
                label="自我介绍 Markdown"
                minHeight="280px"
              />
              <div className="form-row">
                <Field label="研究与学习方向 / 技能" hint="用逗号分隔">
                  <DelimitedInput
                    value={draft.skills || []}
                    onChange={(skills) => change("skills", skills)}
                  />
                </Field>
                <Field label="联系邮箱或联系方式">
                  <input
                    value={draft.contact || ""}
                    onChange={(e) => change("contact", e.target.value)}
                  />
                </Field>
              </div>
              <Field label="教育经历 Markdown">
                <textarea
                  rows={4}
                  value={
                    typeof draft.education === "string" ? draft.education : ""
                  }
                  onChange={(e) => change("education", e.target.value)}
                />
              </Field>
              <Field label="GitHub 主页">
                <input
                  type="url"
                  placeholder="https://github.com/…"
                  value={draft.github || ""}
                  onChange={(e) => change("github", e.target.value)}
                />
              </Field>
              <div className="panel-head">
                <h3>社交链接</h3>
                <Button
                  variant="secondary"
                  size="sm"
                  onClick={() =>
                    change("social_links", [
                      ...(draft.social_links || []),
                      { label: "", url: "" },
                    ])
                  }
                >
                  <Plus size={14} />
                  添加链接
                </Button>
              </div>
              {(draft.social_links || []).map((link: Dict, i: number) => (
                <div className="form-row" key={i}>
                  <Field label={`链接 ${i + 1} 名称`}>
                    <input
                      value={link.label || ""}
                      onChange={(e) =>
                        change(
                          "social_links",
                          draft.social_links.map((l: Dict, j: number) =>
                            j === i ? { ...l, label: e.target.value } : l,
                          ),
                        )
                      }
                    />
                  </Field>
                  <Field label={`链接 ${i + 1} 地址`}>
                    <input
                      type="url"
                      value={link.url || ""}
                      onChange={(e) =>
                        change(
                          "social_links",
                          draft.social_links.map((l: Dict, j: number) =>
                            j === i ? { ...l, url: e.target.value } : l,
                          ),
                        )
                      }
                    />
                  </Field>
                  <IconButton
                    label="删除社交链接"
                    onClick={() =>
                      change(
                        "social_links",
                        draft.social_links.filter(
                          (_: Dict, j: number) => j !== i,
                        ),
                      )
                    }
                  >
                    <Trash2 size={15} />
                  </IconButton>
                </div>
              ))}
              <Field label="页脚">
                <input
                  value={draft.footer || ""}
                  onChange={(e) => change("footer", e.target.value)}
                />
              </Field>
            </Section>
            <Section
              title="原创演示内容"
              description="可选添加一组明确标记的示例文章、题目与计划，便于体验后再替换。"
            >
              <Button variant="secondary" onClick={() => setDemoOpen(true)}>
                <Archive size={16} />
                添加演示内容
              </Button>
            </Section>
          </>
        )}
        {tab === "privacy" && (
          <>
            <Section
              title="模块公开范围"
              description="公开页面同时检查模块开关、内容权限与发布状态。关闭后导航、搜索、详情与关联内容一同受限。"
            >
              <div className="module-permissions">
                {Object.entries(moduleLabels).map(([key, label]) => (
                  <label className="permission-row" key={key}>
                    <span className="permission-icon">
                      {draft.modules?.[key] ? (
                        <Globe size={19} />
                      ) : (
                        <Lock size={19} />
                      )}
                    </span>
                    <span>
                      <strong>{label}</strong>
                      <small>
                        {draft.modules?.[key]
                          ? "允许已发布且公开的内容展示"
                          : "仅在自己的工作台中使用"}
                      </small>
                    </span>
                    <input
                      type="checkbox"
                      aria-label={`公开${label}`}
                      checked={!!draft.modules?.[key]}
                      onChange={(e) =>
                        change("modules", {
                          ...draft.modules,
                          [key]: e.target.checked,
                        })
                      }
                    />
                  </label>
                ))}
              </div>
              <p className="form-hint">
                <Shield size={14} />
                私人答案、收藏、熟练度、复习历史和原始面试资料不会随题目公开。
              </p>
            </Section>
            <Section title="查看实际公开效果">
              <Button asChild variant="secondary">
                <Link to="/" target="_blank">
                  打开公开页面
                </Link>
              </Button>
              <p className="muted">
                内容级权限在对应内容的编辑器中设置。面试原始记录可整理为独立、脱敏的公开总结。
              </p>
            </Section>
          </>
        )}
        {tab === "appearance" && (
          <>
            <Section title="视觉与动效">
              <div className="form-row">
                <Field label="默认主题">
                  <select
                    value={draft.theme || "system"}
                    onChange={(e) => change("theme", e.target.value)}
                  >
                    <option value="system">跟随系统</option>
                    <option value="light">浅色</option>
                    <option value="dark">深色</option>
                  </select>
                </Field>
                <Field label="强调色">
                  <div className="color-control">
                    <input
                      type="color"
                      aria-label="选择强调色"
                      value={draft.accent_color || "#2F7A63"}
                      onChange={(e) => change("accent_color", e.target.value)}
                    />
                    <input
                      value={draft.accent_color || "#2F7A63"}
                      onChange={(e) => change("accent_color", e.target.value)}
                      pattern="#[0-9a-fA-F]{6}"
                    />
                  </div>
                </Field>
              </div>
              <div className="form-row">
                <Field label="字体">
                  <select
                    value={draft.font || "system"}
                    onChange={(e) => change("font", e.target.value)}
                  >
                    <option value="system">系统字体 · 离线可用</option>
                    <option value="serif">衬线正文</option>
                    <option value="sans">无衬线正文</option>
                  </select>
                </Field>
                <Field label="内容密度">
                  <select
                    value={draft.density || "comfortable"}
                    onChange={(e) => change("density", e.target.value)}
                  >
                    <option value="comfortable">舒适</option>
                    <option value="compact">紧凑</option>
                  </select>
                </Field>
                <Field label="动效强度">
                  <select
                    value={draft.motion || "standard"}
                    onChange={(e) => change("motion", e.target.value)}
                  >
                    <option value="standard">标准</option>
                    <option value="enhanced">增强</option>
                    <option value="low">低动态</option>
                  </select>
                </Field>
              </div>
              <p className="form-hint">系统设置中的“减少动态效果”始终优先。</p>
            </Section>
            <Section
              title="公开导航顺序"
              description="方向按钮也可通过键盘操作；模块关闭时不会在公开导航中出现。"
            >
              <OrderedChoices
                label="公开导航排序"
                value={draft.nav_order || []}
                choices={moduleLabels}
                onChange={(v) => change("nav_order", v)}
              />
            </Section>
            <Section title="首页内容区域">
              <OrderedChoices
                label="首页模块排序"
                value={draft.home_modules || []}
                choices={{
                  intro: "个人介绍",
                  projects: "精选项目",
                  articles: "近期文字",
                  notes: "技术笔记",
                }}
                onChange={(v) => change("home_modules", v)}
              />
            </Section>
            <ConfigurationExtras value={draft} onChange={change} />
          </>
        )}
        {tab === "review" && (
          <Section
            title="复习与时间"
            description="复习调度使用 Py-FSRS，熟练度是独立的自评状态。"
          >
            <div className="form-row">
              <Field
                label="期望记忆保持率"
                hint="0.70–0.99，越高通常需要更频繁的复习"
              >
                <input
                  type="number"
                  min="0.7"
                  max="0.99"
                  step="0.01"
                  value={draft.review_retention ?? 0.9}
                  onChange={(e) =>
                    change("review_retention", Number(e.target.value))
                  }
                />
              </Field>
              <Field label="每批待复习数量" hint="控制每次加载的待复习卡片数。">
                <input
                  type="number"
                  min="1"
                  max="500"
                  value={draft.review_daily_limit ?? 50}
                  onChange={(e) =>
                    change("review_daily_limit", Number(e.target.value))
                  }
                />
              </Field>
            </div>
            <Field label="学习日历时区">
              <input
                list="timezone-options"
                value={draft.timezone || "Asia/Shanghai"}
                onChange={(e) => change("timezone", e.target.value)}
              />
              <datalist id="timezone-options">
                <option value="Asia/Shanghai" />
                <option value="Asia/Tokyo" />
                <option value="Europe/London" />
                <option value="America/New_York" />
                <option value="UTC" />
              </datalist>
            </Field>
            <p className="muted">
              数据库统一存储 UTC
              时间；今日任务、学习日历与统计按这里设置的时区划分日期。
            </p>
          </Section>
        )}
        {tab === "account" && (
          <Section
            title="账号与安全"
            description="更改账号后，已登录会话会失效。没有默认密码或公开注册。"
          >
            <Field label="新用户名（可留空）">
              <input
                autoComplete="username"
                value={account.username}
                onChange={(e) =>
                  setAccount({ ...account, username: e.target.value })
                }
              />
            </Field>
            <Field label="当前密码">
              <input
                type="password"
                autoComplete="current-password"
                value={account.current_password}
                onChange={(e) =>
                  setAccount({ ...account, current_password: e.target.value })
                }
              />
            </Field>
            <Field label="新密码（可留空）">
              <input
                type="password"
                autoComplete="new-password"
                minLength={10}
                value={account.new_password}
                onChange={(e) =>
                  setAccount({ ...account, new_password: e.target.value })
                }
              />
            </Field>
            <Button
              onClick={() => void changeAccount()}
              disabled={
                !account.current_password ||
                (!account.username && !account.new_password)
              }
              busy={accountBusy}
            >
              更新账号
            </Button>
          </Section>
        )}
        {tab === "backup" && (
          <>
            <Section
              title="完整备份"
              description="包含数据库、附件与校验清单，可下载后保存到其他位置。"
            >
              <Button onClick={() => void createBackup()} busy={backupBusy}>
                <Archive size={16} />
                创建完整备份
              </Button>
              <div className="backup-list">
                {backups.isLoading ? (
                  <Loading />
                ) : backups.isError ? (
                  <ErrorState error={backups.error} />
                ) : ((backups.data?.items || backups.data || []) as Dict[])
                    .length ? (
                  ((backups.data?.items || backups.data || []) as Dict[]).map(
                    (b) => (
                      <div className="backup-row" key={b.filename}>
                        <div>
                          <strong>{b.filename}</strong>
                          <small>
                            {((b.size || 0) / 1024 / 1024).toFixed(2)} MB ·{" "}
                            {dateLabel(b.created_at, true)}
                          </small>
                        </div>
                        <Button
                          variant="secondary"
                          size="sm"
                          onClick={() =>
                            download(
                              `/backup/${encodeURIComponent(b.filename)}`,
                              b.filename,
                            ).catch(errorToast)
                          }
                        >
                          <Download size={14} />
                          下载
                        </Button>
                      </div>
                    ),
                  )
                ) : (
                  <Empty
                    title="还没有备份"
                    description="创建第一份完整备份后会显示在这里。"
                  />
                )}
              </div>
            </Section>
            <Section
              title="恢复备份"
              description="先校验文件清单与完整性。恢复前自动备份当前数据，恢复后需要重新登录。"
            >
              <Field label="备份 ZIP 文件">
                <input
                  type="file"
                  accept=".zip,application/zip"
                  onChange={(e) => {
                    setRestoreFile(e.target.files?.[0] || null);
                    setValidation(null);
                    setConfirmText("");
                  }}
                />
              </Field>
              <Button
                variant="secondary"
                disabled={!restoreFile}
                busy={backupBusy}
                onClick={() => void validateBackup()}
              >
                校验备份
              </Button>
              {validation && (
                <div className="backup-validation">
                  <Badge tone="green">
                    <Check size={14} />
                    校验通过
                  </Badge>
                  <pre>{JSON.stringify(validation, null, 2)}</pre>
                  <Field label="输入 RESTORE 确认恢复">
                    <input
                      value={confirmText}
                      autoComplete="off"
                      onChange={(e) => setConfirmText(e.target.value)}
                    />
                  </Field>
                  <Button
                    variant="danger"
                    disabled={confirmText !== "RESTORE"}
                    busy={restoring}
                    onClick={() => void restore()}
                  >
                    恢复此备份
                  </Button>
                </div>
              )}
            </Section>
          </>
        )}
        {tab === "audit" && (
          <Section
            title="操作记录"
            description="记录内容、权限、复习与恢复等关键操作。"
          >
            <div className="data-table-wrap">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>时间</th>
                    <th>操作</th>
                    <th>对象</th>
                    <th>详情</th>
                  </tr>
                </thead>
                <tbody>
                  {auditQuery.data?.items?.map((row: Dict) => (
                    <tr key={row.id}>
                      <td>{dateLabel(row.created_at, true)}</td>
                      <td>{row.action}</td>
                      <td>
                        {row.entity} #{row.entity_id}
                      </td>
                      <td>
                        <code>{JSON.stringify(row.details)}</code>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {auditQuery.isLoading && <Loading />}
            {auditQuery.isError && <ErrorState error={auditQuery.error} />}
            <div className="pagination">
              <Button
                variant="ghost"
                disabled={auditPage === 1}
                onClick={() => setAuditPage((p) => p - 1)}
              >
                上一页
              </Button>
              <span>第 {auditPage} 页</span>
              <Button
                variant="ghost"
                disabled={auditPage * 30 >= (auditQuery.data?.total || 0)}
                onClick={() => setAuditPage((p) => p + 1)}
              >
                下一页
              </Button>
            </div>
          </Section>
        )}
      </div>
      <Modal
        open={demoOpen}
        onOpenChange={setDemoOpen}
        title="添加原创演示内容"
        description="会创建明确标记的示例，保留现有内容；你可以之后在内容列表删除它们。"
      >
        <div className="modal-actions">
          <Button variant="secondary" onClick={() => setDemoOpen(false)}>
            取消
          </Button>
          <Button
            onClick={async () => {
              try {
                await post("/admin/seed-demo");
                await refresh();
                setDemoOpen(false);
                toast("演示内容已添加");
              } catch (e) {
                errorToast(e);
              }
            }}
          >
            确认添加
          </Button>
        </div>
      </Modal>
    </>
  );
}

export function CategoriesPage() {
  const location = useLocation();
  return <TaxonomyManagement key={location.key} />;
}

function TaxonomyManagement() {
  const categories = useQuery<PageResult<Category>>({
    queryKey: ["categories"],
    queryFn: () => api("/categories"),
  });
  const tags = useQuery<PageResult<Dict>>({
    queryKey: ["tags"],
    queryFn: () => api("/tags"),
  });
  const location = useLocation(),
    nav = useNavigate();
  const [selection, setSelection] = useSearchParams();
  const tab = location.pathname.endsWith("/tags") ? "tags" : "categories";
  const focusId = Number(selection.get("selected")) || 0;
  const displayed = tab === "categories" ? categories : tags;
  const highlighted = displayed.data?.items.find((row) => row.id === focusId);
  useEffect(() => {
    if (highlighted) {
      const frame = requestAnimationFrame(() => {
        const row = document.getElementById("taxonomy-selected-" + focusId);
        row?.focus({ preventScroll: true });
        row?.scrollIntoView({ block: "center" });
      });
      return () => cancelAnimationFrame(frame);
    }
  }, [focusId, highlighted]);
  const setTab = (next: string) =>
    nav(next === "tags" ? "/workspace/tags" : "/workspace/categories");
  const [q, setQ] = useState(""),
    [editing, setEditing] = useState<Dict | null>(null),
    [kind, setKind] = useState<"categories" | "tags">("categories"),
    [busy, setBusy] = useState(false),
    [action, setAction] = useState<{
      kind: "categories" | "tags";
      type: "merge" | "delete";
      item: Dict;
      impact?: Dict;
    } | null>(null),
    [target, setTarget] = useState(""),
    [collapsed, setCollapsed] = useState<number[]>([]);
  const list = categories.data?.items || [];
  function begin(type: "categories" | "tags", item?: Dict) {
    setKind(type);
    setEditing(
      item
        ? { ...item }
        : {
            name: "",
            parent_id: null,
            color: "#2F7A63",
            icon: "folder",
            sort_order: 0,
            aliases: [],
          },
    );
  }
  function descendant(id: number, parent: number | null): boolean {
    const seen = new Set<number>();
    let current = parent;
    while (current) {
      if (current === id) return true;
      if (seen.has(current)) return true;
      seen.add(current);
      current = list.find((c) => c.id === current)?.parent_id || null;
    }
    return false;
  }
  async function save() {
    if (!editing?.name.trim()) return;
    setBusy(true);
    try {
      const data =
        kind === "categories"
          ? {
              name: editing.name,
              aliases: editing.aliases || [],
              parent_id: editing.parent_id,
              color: editing.color,
              icon: editing.icon,
              sort_order: editing.sort_order,
            }
          : {
              name: editing.name,
              aliases: editing.aliases || [],
              color: editing.color,
            };
      if (editing.id) await patch(`/${kind}/${editing.id}`, data);
      else await post(`/${kind}`, data);
      setEditing(null);
      await refresh();
      toast(kind === "categories" ? "分类已保存" : "标签已保存");
    } catch (e) {
      errorToast(e);
    } finally {
      setBusy(false);
    }
  }
  async function ask(
    item: Dict,
    type: "merge" | "delete",
    entity: "categories" | "tags",
  ) {
    try {
      const impact =
        entity === "categories"
          ? await api(`/categories/${item.id}/impact`)
          : undefined;
      setAction({ item, type, kind: entity, impact });
      setTarget("");
    } catch (e) {
      errorToast(e);
    }
  }
  async function execute() {
    if (!action) return;
    setBusy(true);
    try {
      if (action.type === "merge")
        await post(`/${action.kind}/${action.item.id}/merge`, {
          target_id: Number(target),
        });
      else
        await del(
          `/${action.kind}/${action.item.id}${target ? "?move_to=" + target : ""}`,
        );
      setAction(null);
      await refresh();
      toast("分类与内容关系已更新");
    } catch (e) {
      errorToast(e);
    } finally {
      setBusy(false);
    }
  }
  async function reorder(item: Category, delta: number) {
    const siblings = list.filter((c) => c.parent_id === item.parent_id);
    const index = siblings.findIndex((c) => c.id === item.id);
    if (index + delta < 0 || index + delta >= siblings.length) return;
    const ordered = [...siblings];
    [ordered[index], ordered[index + delta]] = [
      ordered[index + delta],
      ordered[index],
    ];
    try {
      await post("/categories/reorder", { ids: ordered.map((c) => c.id) });
      await refresh();
    } catch (e) {
      errorToast(e);
    }
  }
  const matches = (c: Category) =>
    [c.name, ...(c.aliases || [])].some((name) =>
      name.toLowerCase().includes(q.toLowerCase()),
    );
  function tree(parent: number | null, depth = 0): ReactNode {
    return list
      .filter((c) => c.parent_id === parent)
      .map((c) => {
        const children = list.filter((v) => v.parent_id === c.id);
        if (
          q &&
          !matches(c) &&
          !list.some((v) => descendant(c.id, v.parent_id) && matches(v))
        )
          return null;
        return (
          <div key={c.id}>
            <div
              id={c.id === focusId ? "taxonomy-selected-" + c.id : undefined}
              tabIndex={c.id === focusId ? -1 : undefined}
              aria-current={c.id === focusId ? "true" : undefined}
              className="taxonomy-row"
              style={{ paddingLeft: 16 + depth * 20 }}
            >
              <div className="taxonomy-name">
                {children.length ? (
                  <IconButton
                    label={collapsed.includes(c.id) ? "展开分类" : "收起分类"}
                    onClick={() =>
                      setCollapsed((s) =>
                        s.includes(c.id)
                          ? s.filter((v) => v !== c.id)
                          : [...s, c.id],
                      )
                    }
                  >
                    <ChevronDown
                      size={15}
                      style={{
                        transform: collapsed.includes(c.id)
                          ? "rotate(-90deg)"
                          : undefined,
                      }}
                    />
                  </IconButton>
                ) : (
                  <Folder size={17} color={c.color} />
                )}
                <span>
                  <strong>{c.name}</strong>
                  <small>
                    {c.count || 0} 条内容
                    {c.aliases?.length ? " · " + c.aliases.join("、") : ""}
                  </small>
                </span>
              </div>
              <div className="row-actions">
                <IconButton
                  label={`上移${c.name}`}
                  onClick={() => void reorder(c, -1)}
                >
                  <ChevronUp size={15} />
                </IconButton>
                <IconButton
                  label={`下移${c.name}`}
                  onClick={() => void reorder(c, 1)}
                >
                  <ChevronDown size={15} />
                </IconButton>
                <IconButton
                  label={`编辑${c.name}`}
                  onClick={() => begin("categories", c)}
                >
                  <Edit3 size={15} />
                </IconButton>
                <IconButton
                  label={`合并${c.name}`}
                  onClick={() => void ask(c, "merge", "categories")}
                >
                  <Merge size={15} />
                </IconButton>
                <IconButton
                  label={`删除${c.name}`}
                  onClick={() => void ask(c, "delete", "categories")}
                >
                  <Trash2 size={15} />
                </IconButton>
              </div>
            </div>
            {!collapsed.includes(c.id) && tree(c.id, depth + 1)}
          </div>
        );
      });
  }
  return (
    <>
      <PageHead
        title="分类与标签"
        description="知识的结构由你定义。移动、合并与重命名都保留内容关联。"
        actions={
          <Button onClick={() => begin(tab as "categories" | "tags")}>
            <Plus size={16} />
            {tab === "categories" ? "新建分类" : "新建标签"}
          </Button>
        }
      />
      <Tabs
        group="taxonomy"
        items={[
          {
            value: "categories",
            label: "知识分类",
            count: categories.data?.total,
          },
          { value: "tags", label: "标签管理", count: tags.data?.total },
        ]}
        value={tab}
        onChange={setTab}
      />
      {focusId > 0 && displayed.isSuccess && !highlighted && (
        <p role="status">
          此项已不存在。{" "}
          <button onClick={() => setSelection({}, { replace: true })}>
            返回全部
          </button>
        </p>
      )}
      <div className="list-toolbar">
        <div className="search-field">
          <Search size={17} />
          <input
            aria-label="搜索分类或标签"
            placeholder="搜索名称…"
            value={q}
            onChange={(e) => setQ(e.target.value)}
          />
        </div>
      </div>
      <div {...tabPanel("taxonomy", tab)}>
        {tab === "categories" ? (
          categories.isLoading ? (
            <Loading />
          ) : categories.isError ? (
            <ErrorState error={categories.error} />
          ) : (
            <div className="taxonomy-tree">
              {list.length ? (
                tree(null)
              ) : (
                <Empty
                  title="从一个分类开始"
                  action={
                    <Button onClick={() => begin("categories")}>
                      新建分类
                    </Button>
                  }
                />
              )}
            </div>
          )
        ) : tags.isLoading ? (
          <Loading />
        ) : tags.isError ? (
          <ErrorState error={tags.error} />
        ) : (
          <div className="tag-management">
            {tags.data?.items
              .filter((t) => t.name.toLowerCase().includes(q.toLowerCase()))
              .map((t) => (
                <div
                  className="tag-management-row"
                  key={t.id}
                  id={
                    t.id === focusId ? "taxonomy-selected-" + t.id : undefined
                  }
                  tabIndex={t.id === focusId ? -1 : undefined}
                  aria-current={t.id === focusId ? "true" : undefined}
                >
                  <span className="tag-color" style={{ background: t.color }} />
                  <div>
                    <strong>{t.name}</strong>
                    <small>
                      {t.aliases?.length
                        ? "别名：" + t.aliases.join("、")
                        : "暂无别名"}
                    </small>
                  </div>
                  <div className="row-actions">
                    <IconButton
                      label={`编辑标签${t.name}`}
                      onClick={() => begin("tags", t)}
                    >
                      <Edit3 size={16} />
                    </IconButton>
                    <IconButton
                      label={`合并标签${t.name}`}
                      onClick={() => void ask(t, "merge", "tags")}
                    >
                      <Merge size={16} />
                    </IconButton>
                    <IconButton
                      label={`删除标签${t.name}`}
                      onClick={() => void ask(t, "delete", "tags")}
                    >
                      <Trash2 size={16} />
                    </IconButton>
                  </div>
                </div>
              ))}
            {!tags.data?.total && (
              <Empty
                title="标签让内容更容易找到"
                action={<Button onClick={() => begin("tags")}>新建标签</Button>}
              />
            )}
          </div>
        )}
      </div>
      <Modal
        open={!!editing}
        onOpenChange={(v) => !v && setEditing(null)}
        title={`${editing?.id ? "编辑" : "新建"}${kind === "categories" ? "分类" : "标签"}`}
      >
        <Field label={kind === "categories" ? "分类名称" : "标签名称"}>
          <input
            value={editing?.name || ""}
            onChange={(e) =>
              setEditing((s) => ({ ...s!, name: e.target.value }))
            }
            maxLength={120}
          />
        </Field>
        {kind === "categories" ? (
          <>
            <Field label="上级分类">
              <select
                value={editing?.parent_id || ""}
                onChange={(e) =>
                  setEditing((s) => ({
                    ...s!,
                    parent_id: e.target.value ? Number(e.target.value) : null,
                  }))
                }
              >
                <option value="">根分类</option>
                {list
                  .filter(
                    (c) =>
                      c.id !== editing?.id &&
                      !descendant(editing?.id, c.parent_id),
                  )
                  .map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.name}
                    </option>
                  ))}
              </select>
            </Field>
            <div className="form-row">
              <Field label="分类图标">
                <select
                  value={editing?.icon || "folder"}
                  onChange={(e) =>
                    setEditing((s) => ({ ...s!, icon: e.target.value }))
                  }
                >
                  <option value="folder">文件夹</option>
                  <option value="code">代码</option>
                  <option value="network">网络</option>
                  <option value="cpu">硬件</option>
                  <option value="book">知识</option>
                </select>
              </Field>
              <Field label="排序值">
                <input
                  type="number"
                  value={editing?.sort_order || 0}
                  onChange={(e) =>
                    setEditing((s) => ({
                      ...s!,
                      sort_order: Number(e.target.value),
                    }))
                  }
                />
              </Field>
            </div>
          </>
        ) : null}
        <Field
          label={kind === "categories" ? "分类别名" : "标签别名"}
          hint={
            kind === "categories"
              ? "多个名称用逗号分隔。AI 自动整理时会发送别名，用于复用此分类。"
              : "多个别名用逗号分隔"
          }
        >
          <DelimitedInput
            value={editing?.aliases || []}
            onChange={(aliases) =>
              setEditing((s) => ({
                ...s!,
                aliases,
              }))
            }
          />
        </Field>
        <Field label="标记颜色">
          <input
            type="color"
            value={editing?.color || "#2F7A63"}
            onChange={(e) =>
              setEditing((s) => ({ ...s!, color: e.target.value }))
            }
          />
        </Field>
        <div className="modal-actions">
          <Button variant="secondary" onClick={() => setEditing(null)}>
            取消
          </Button>
          <Button
            busy={busy}
            disabled={!editing?.name?.trim()}
            onClick={() => void save()}
          >
            {kind === "categories" ? "保存分类" : "保存标签"}
          </Button>
        </div>
      </Modal>
      <Modal
        open={!!action}
        onOpenChange={(v) => !v && setAction(null)}
        title={`${action?.type === "merge" ? "合并" : "删除"}「${action?.item.name || ""}」`}
        description={
          action?.kind === "categories"
            ? `直接关联 ${action.impact?.content_count || 0} 条内容、${action.impact?.child_count || 0} 个子分类。选择目标可保留并迁移关联。`
            : "标签合并会同步更新内容标签；删除标签不会删除内容。"
        }
      >
        {(action?.type === "merge" || action?.kind === "categories") && (
          <Field label="迁移或合并目标">
            <select value={target} onChange={(e) => setTarget(e.target.value)}>
              <option value="">
                {action?.type === "delete"
                  ? "不迁移（仅适用于空分类）"
                  : "请选择目标"}
              </option>
              {(action?.kind === "categories" ? list : tags.data?.items || [])
                .filter(
                  (c) =>
                    c.id !== action?.item.id &&
                    (action?.kind !== "categories" ||
                      !descendant(action.item.id, c.parent_id)),
                )
                .map((c) => (
                  <option value={c.id} key={c.id}>
                    {c.name}
                  </option>
                ))}
            </select>
          </Field>
        )}
        <div className="modal-actions">
          <Button variant="secondary" onClick={() => setAction(null)}>
            取消
          </Button>
          <Button
            variant={action?.type === "delete" ? "danger" : "default"}
            busy={busy}
            disabled={action?.type === "merge" && !target}
            onClick={() => void execute()}
          >
            {action?.type === "merge" ? "确认合并" : "确认删除"}
          </Button>
        </div>
      </Modal>
    </>
  );
}

type Attachment = {
  id: number;
  name: string;
  mime_type: string;
  size: number;
  created_at: string;
  url: string;
  is_public: boolean;
  references: { content_id: number; public: boolean }[];
  import_count: number;
  revision_count: number;
  profile_fields: string[];
  public_reusable: boolean;
  sha256: string;
};
export function FilesPage() {
  const [q, setQ] = useState(""),
    [orphaned, setOrphaned] = useState(false),
    [page, setPage] = useState(1),
    [selected, setSelected] = useState<number[]>([]),
    [preview, setPreview] = useState<Attachment | null>(null),
    [text, setText] = useState(""),
    [renaming, setRenaming] = useState<Attachment | null>(null),
    [name, setName] = useState(""),
    [deleteIds, setDeleteIds] = useState<number[]>([]),
    [progress, setProgress] = useState<number | null>(null),
    [busy, setBusy] = useState(false);
  const debounced = useDebounce(q);
  const input = useRef<HTMLInputElement>(null);
  const search = useRef<HTMLInputElement>(null);
  const query = useQuery<PageResult<Attachment>>({
    queryKey: ["files", debounced, orphaned, page],
    queryFn: () =>
      api(`/files?${params({ q: debounced, orphaned, page, page_size: 30 })}`),
  });
  const list = query.data?.items || [];
  const filtered = !!debounced || orphaned;
  async function add(files: FileList | null) {
    if (!files?.length) return;
    setProgress(0);
    try {
      for (const file of Array.from(files)) {
        await upload(file, "/files", setProgress);
      }
      await refresh();
      toast("文件已上传");
    } catch (e) {
      errorToast(e);
    } finally {
      setProgress(null);
      if (input.current) input.current.value = "";
    }
  }
  async function inspect(file: Attachment) {
    setPreview(file);
    setText("");
    if (file.mime_type.startsWith("text/")) {
      try {
        const response = await fetch(file.url, { credentials: "same-origin" });
        if (!response.ok) throw new Error("预览加载失败");
        setText(await response.text());
      } catch (e) {
        errorToast(e);
      }
    }
  }
  async function remove() {
    setBusy(true);
    try {
      if (deleteIds.length === 1)
        await del(`/files/${deleteIds[0]}?confirm=true`);
      else await post("/files/batch-delete", { ids: deleteIds });
      setDeleteIds([]);
      setSelected([]);
      await refresh();
      toast("附件已删除");
    } catch (e) {
      errorToast(e);
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      <PageHead
        title="文件与附件"
        description="管理原始资料、内容插图与引用关系。文件默认仅自己可见。"
        actions={
          <>
            <Button
              variant="secondary"
              disabled={!selected.length}
              onClick={() => setDeleteIds(selected)}
            >
              <Trash2 size={16} />
              删除所选
            </Button>
            <Button
              busy={progress !== null}
              onClick={() => input.current?.click()}
            >
              <Upload size={16} />
              上传文件
            </Button>
            <input
              ref={input}
              hidden
              type="file"
              multiple
              aria-label="上传附件文件"
              accept=".pdf,.png,.jpg,.jpeg,.webp,.md,.txt"
              onChange={(e) => void add(e.target.files)}
            />
          </>
        }
      />
      <div className="list-toolbar">
        <div className="search-field">
          <Search size={17} />
          <input
            ref={search}
            aria-label="搜索文件"
            value={q}
            placeholder="搜索文件名…"
            onChange={(e) => {
              setQ(e.target.value);
              setPage(1);
            }}
          />
        </div>
        <label className="checkbox-field">
          <input
            type="checkbox"
            checked={orphaned}
            onChange={(e) => {
              setOrphaned(e.target.checked);
              setPage(1);
            }}
          />
          仅显示未引用文件
        </label>
        <span className="muted">{query.data?.total || 0} 个文件</span>
      </div>
      {progress !== null && (
        <div className="upload-status" role="status">
          <span>正在上传 {progress}%</span>
          <progress value={progress} max={100} />
        </div>
      )}
      {query.isLoading ? (
        <Loading />
      ) : query.isError ? (
        <ErrorState error={query.error} />
      ) : !list.length ? (
        <Empty
          icon={<FileText size={28} />}
          title={filtered ? "没有匹配的文件" : "资料会在这里安放"}
          description={
            filtered
              ? "试试其他文件名，或清除筛选查看全部文件。"
              : "支持 PDF、图片、Markdown 与文本文件。"
          }
          action={
            filtered ? (
              <Button
                variant="secondary"
                onClick={() => {
                  setQ("");
                  setOrphaned(false);
                  setPage(1);
                  search.current?.focus();
                }}
              >
                清除筛选
              </Button>
            ) : (
              <Button onClick={() => input.current?.click()}>上传文件</Button>
            )
          }
        />
      ) : (
        <div className="data-table-wrap files-manager-table">
          <table className="data-table" aria-label="附件列表">
            <thead>
              <tr>
                <th>
                  <label className="files-manager-select-all">
                    <input
                      type="checkbox"
                      aria-label="选择全部文件"
                      checked={selected.length === list.length && !!list.length}
                      onChange={(e) =>
                        setSelected(
                          e.target.checked ? list.map((f) => f.id) : [],
                        )
                      }
                    />
                    <span className="files-manager-mobile-label">全选本页</span>
                  </label>
                </th>
                <th>文件</th>
                <th>大小</th>
                <th>引用</th>
                <th>公开状态</th>
                <th>上传时间</th>
                <th>操作</th>
              </tr>
            </thead>
            <tbody>
              {list.map((f) => (
                <tr key={f.id}>
                  <td className="files-manager-select">
                    <label>
                      <input
                        type="checkbox"
                        aria-label={`选择文件${f.name}`}
                        checked={selected.includes(f.id)}
                        onChange={(e) =>
                          setSelected((s) =>
                            e.target.checked
                              ? [...s, f.id]
                              : s.filter((id) => id !== f.id),
                          )
                        }
                      />
                    </label>
                  </td>
                  <td className="files-manager-name">
                    <button
                      className="file-name"
                      onClick={() => void inspect(f)}
                    >
                      {f.mime_type.startsWith("image/") ? (
                        <Image size={19} />
                      ) : (
                        <FileText size={19} />
                      )}
                      <span>
                        {f.name}
                        <small>{f.mime_type}</small>
                      </span>
                    </button>
                  </td>
                  <td className="files-manager-size">
                    <span className="files-manager-mobile-label">大小</span>
                    {(f.size / 1024).toFixed(1)} KB
                  </td>
                  <td className="files-manager-references">
                    <span className="files-manager-mobile-label">引用</span>
                    {f.references.length +
                      f.import_count +
                      f.revision_count +
                      f.profile_fields.length}{" "}
                    处
                  </td>
                  <td className="files-manager-privacy">
                    <label className="checkbox-field">
                      <input
                        aria-label={`公开附件${f.name}`}
                        type="checkbox"
                        checked={f.is_public}
                        onChange={async (e) => {
                          try {
                            await patch(`/files/${f.id}`, {
                              is_public: e.target.checked,
                            });
                            await refresh();
                            toast("附件权限已更新");
                          } catch (err) {
                            errorToast(err);
                          }
                        }}
                      />
                      <span>
                        {f.public_reusable
                          ? "允许在公开内容中复用"
                          : f.is_public
                            ? "仅授权既有引用"
                            : "私有（可授权公开复用）"}
                      </span>
                    </label>
                  </td>
                  <td className="files-manager-date">
                    <span className="files-manager-mobile-label">上传于</span>
                    {dateLabel(f.created_at)}
                  </td>
                  <td className="files-manager-actions">
                    <div className="row-actions">
                      <IconButton
                        className="files-manager-action"
                        label={`下载${f.name}`}
                        onClick={() =>
                          download(`/files/${f.id}/download`, f.name).catch(
                            errorToast,
                          )
                        }
                      >
                        <Download size={16} />
                        <span className="files-manager-mobile-label">下载</span>
                      </IconButton>
                      <IconButton
                        className="files-manager-action"
                        label={`重命名${f.name}`}
                        onClick={() => {
                          setRenaming(f);
                          setName(f.name);
                        }}
                      >
                        <Edit3 size={16} />
                        <span className="files-manager-mobile-label">
                          重命名
                        </span>
                      </IconButton>
                      <IconButton
                        className="files-manager-action"
                        label={`删除附件${f.name}`}
                        onClick={() => setDeleteIds([f.id])}
                      >
                        <Trash2 size={16} />
                        <span className="files-manager-mobile-label">删除</span>
                      </IconButton>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <div className="pagination">
        <Button
          variant="ghost"
          disabled={page === 1}
          onClick={() => setPage((p) => p - 1)}
        >
          上一页
        </Button>
        <span>第 {page} 页</span>
        <Button
          variant="ghost"
          disabled={page * 30 >= (query.data?.total || 0)}
          onClick={() => setPage((p) => p + 1)}
        >
          下一页
        </Button>
      </div>
      <Modal
        open={!!preview}
        onOpenChange={(v) => !v && setPreview(null)}
        title={preview?.name || "文件预览"}
        wide
      >
        {preview && (
          <>
            <div className="file-preview">
              {preview.mime_type.startsWith("image/") ? (
                <img src={preview.url} alt={preview.name} />
              ) : preview.mime_type === "application/pdf" ? (
                <iframe src={preview.url} title={`PDF 预览：${preview.name}`} />
              ) : (
                <pre>{text || "正在加载文本…"}</pre>
              )}
            </div>
            <div className="file-reference-list">
              <h3>引用关系</h3>
              {preview.references.map((r) => (
                <Link
                  key={r.content_id}
                  to={`/workspace/editor/${r.content_id}`}
                  onClick={() => setPreview(null)}
                >
                  内容 #{r.content_id} ·{" "}
                  {r.public ? "允许公开引用" : "私有引用"}
                </Link>
              ))}
              {preview.import_count > 0 && (
                <Link to="/workspace/import" onClick={() => setPreview(null)}>
                  {preview.import_count} 个文档导入任务
                </Link>
              )}
              {preview.revision_count > 0 && (
                <p>保留于 {preview.revision_count} 个历史版本</p>
              )}
              {preview.profile_fields.length > 0 && (
                <p>
                  站点设置 ·{" "}
                  {preview.profile_fields
                    .map(
                      (k) =>
                        (
                          ({
                            avatar: "头像",
                            logo: "标志",
                            favicon: "站点图标",
                          }) as Record<string, string>
                        )[k] || k,
                    )
                    .join("、")}
                </p>
              )}
              {!preview.references.length &&
                !preview.import_count &&
                !preview.revision_count &&
                !preview.profile_fields.length && (
                  <p>暂未被内容或导入任务引用。</p>
                )}
              <small className="file-hash">SHA-256: {preview.sha256}</small>
            </div>
          </>
        )}
      </Modal>
      <Modal
        open={!!renaming}
        onOpenChange={(v) => !v && setRenaming(null)}
        title="重命名文件"
      >
        <Field label="文件名" hint="保留原文件扩展名">
          <input value={name} onChange={(e) => setName(e.target.value)} />
        </Field>
        <Button
          onClick={async () => {
            try {
              await patch(`/files/${renaming!.id}`, { name });
              setRenaming(null);
              await refresh();
              toast("文件名已更新");
            } catch (e) {
              errorToast(e);
            }
          }}
          disabled={!name.trim()}
        >
          保存文件名
        </Button>
      </Modal>
      <Modal
        open={!!deleteIds.length}
        onOpenChange={(v) => !v && setDeleteIds([])}
        title={`删除 ${deleteIds.length} 个附件？`}
        description="只允许删除未被引用的文件。已关联内容或导入任务的附件会保留，并显示影响范围。"
      >
        <div className="delete-impact">
          {list
            .filter((f) => deleteIds.includes(f.id))
            .map((f) => (
              <p key={f.id}>
                <strong>{f.name}</strong>
                <span>
                  {f.references.length} 条内容 · {f.import_count} 个导入任务 ·{" "}
                  {f.revision_count} 个历史版本 · {f.profile_fields.length}{" "}
                  项设置
                </span>
              </p>
            ))}
        </div>
        <div className="modal-actions">
          <Button variant="secondary" onClick={() => setDeleteIds([])}>
            取消
          </Button>
          <Button
            variant="danger"
            busy={busy}
            disabled={list.some(
              (f) =>
                deleteIds.includes(f.id) &&
                (f.references.length > 0 ||
                  f.import_count > 0 ||
                  f.revision_count > 0 ||
                  f.profile_fields.length > 0),
            )}
            onClick={() => void remove()}
          >
            确认删除附件
          </Button>
        </div>
      </Modal>
    </>
  );
}
