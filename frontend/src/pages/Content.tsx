import { lazy, Suspense, useEffect, useRef, useState } from "react";
import { Link, useNavigate, useParams, useLocation } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  useReactTable,
  getCoreRowModel,
  flexRender,
  type ColumnDef,
} from "@tanstack/react-table";
import { AnimatePresence, motion } from "motion/react";
import {
  Plus,
  Search,
  Star,
  Trash2,
  Download,
  Edit3,
  History,
  Save,
  Check,
  Copy,
  Eye,
  BookOpen,
  ChevronRight,
  ChevronDown,
  PanelLeftClose,
  PanelLeftOpen,
  X,
  Upload,
  FileText,
  Pin,
} from "lucide-react";
import {
  api,
  post,
  patch,
  del,
  download,
  refresh,
  upload,
  params,
} from "../lib/api";
import {
  type ContentInput,
  collectionQuery,
  contentQuery,
  invalidateContent,
  invalidatePersonal,
} from "../lib/contentApi";
import {
  collectionBack,
  withReturnTo,
  useCollectionRoute,
  useCollectionScroll,
} from "../lib/collectionRoute";
import { useContentDraft } from "../lib/useContentDraft";
import { dateLabel, useDebounce } from "../lib/hooks";
import { toast, errorToast, useUI } from "../lib/store";
import {
  kindLabels,
  kindModules,
  type Settings,
  difficultyLabels,
  masteryLabels,
  type Kind,
  type Content,
  type Category,
  type PageResult,
} from "../lib/types";
import {
  Button,
  IconButton,
  PageHead,
  Empty,
  Loading,
  ErrorState,
  Badge,
  Modal,
  Field,
  Tabs,
  tabPanel,
  cn,
} from "../components/ui";
import { QuestionReader } from "../components/QuestionReader";
import { PublicationPanel } from "../components/PublicationPanel";
import { ProjectMediaPicker } from "../components/ProjectMediaPicker";
import { RelatedQuestionPicker } from "../components/RelatedQuestionPicker";
import { RestoreContentDialog } from "../components/RestoreContentDialog";
import { Markdown, MarkdownEditor } from "../components/markdown/Deferred";
import { KnowledgeLinks } from "../components/KnowledgeLinks";
import { ContentRelations } from "../components/ContentRelations";
import { RevisionChanges } from "../components/RevisionChanges";
import { ContentReading } from "../components/ContentReading";
import { DelimitedInput } from "../components/DelimitedInput";
const DocumentEditor = lazy(
  () => import("../components/markdown/DocumentEditor"),
);
const Dossier = lazy(() =>
  import("../components/ProjectDossier").then((m) => ({ default: m.Dossier })),
);
const kindDescriptions: Record<Kind, string> = {
  question: "把知识串成体系，把答案变成自己的表达。",
  note: "记录值得留下的理解，连接每一次新的发现。",
  article: "整理思路，写给未来的自己，也分享给同路人。",
  algorithm: "记录思路、多个解法与每一次灵光乍现。",
  interview: "复盘真实经历，把薄弱点变成下一步行动。",
  project: "记录从想法到实现的每个重要细节。",
  page: "用 Markdown 创建属于自己的独立页面。",
};
function CategoryNode({
  cat,
  all,
  selected,
  onSelect,
  depth = 0,
}: {
  cat: Category;
  all: Category[];
  selected: number | null;
  onSelect: (id: number | null) => void;
  depth?: number;
}) {
  const [open, setOpen] = useState(true);
  const children = all.filter((c) => c.parent_id === cat.id);
  return (
    <div>
      <div
        className={cn("category-node", selected === cat.id && "active")}
        style={{ paddingLeft: 12 + depth * 13 }}
      >
        {children.length ? (
          <button
            className="tree-expander"
            aria-label={open ? "收起分类" : "展开分类"}
            onClick={() => setOpen(!open)}
          >
            {open ? <ChevronDown size={13} /> : <ChevronRight size={13} />}
          </button>
        ) : (
          <span
            className="category-dot"
            style={{ background: cat.color || "var(--accent)" }}
          />
        )}
        <button className="category-name" onClick={() => onSelect(cat.id)}>
          {cat.name}
          {!!cat.count && (
            <span
              className="category-mastery-track"
              title={`已标记掌握 ${cat.mastered || 0} / ${cat.count} 条内容`}
            >
              <span
                style={{
                  width: `${Math.min(100, ((cat.mastered || 0) / cat.count) * 100)}%`,
                }}
              />
            </span>
          )}
        </button>
        <small>{cat.count ?? cat.question_count ?? ""}</small>
      </div>
      <AnimatePresence>
        {open && children.length > 0 && (
          <motion.div
            initial={{ opacity: 0, height: 0 }}
            animate={{ opacity: 1, height: "auto" }}
            exit={{ opacity: 0, height: 0 }}
          >
            {children.map((c) => (
              <CategoryNode
                key={c.id}
                cat={c}
                all={all}
                selected={selected}
                onSelect={onSelect}
                depth={depth + 1}
              />
            ))}
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}
export default function ContentList({
  forcedKind,
  filter,
}: {
  forcedKind?: Kind;
  filter?: "favorite" | "wrong";
}) {
  const { kind: routeKind } = useParams();
  const location = useLocation();
  const questionState =
    new URLSearchParams(location.search).get("question_state") || "";
  const kind = (forcedKind || routeKind || "note") as Kind;
  const qc = useQueryClient();
  const {
    q,
    category,
    difficulty,
    mastery,
    frequency,
    tag,
    status,
    visibility,
    sort,
    page,
    trash,
    item,
    change,
  } = useCollectionRoute();
  const [categorySearch, setCategorySearch] = useState(""),
    [selected, setSelected] = useState<number[]>([]),
    [detail, setDetail] = useState<Content | null>(null),
    [tree, setTree] = useState(true),
    [generatingBatch, setGeneratingBatch] = useState(false),
    [batchOpen, setBatchOpen] = useState(false),
    [batchCategory, setBatchCategory] = useState(""),
    [batchVisibility, setBatchVisibility] = useState(""),
    [batchTags, setBatchTags] = useState(""),
    [deleteOpen, setDeleteOpen] = useState(false),
    [restoreOpen, setRestoreOpen] = useState(false);
  const nav = useNavigate();
  const search = useDebounce(q);
  const query = useQuery({
    ...collectionQuery({
      kind,
      q: search,
      category_id: category,
      difficulty,
      mastery,
      frequency,
      tag,
      status,
      visibility,
      sort,
      page,
      page_size: 30,
      favorite: filter === "favorite" || undefined,
      wrong: filter === "wrong" || undefined,
      question_state:
        kind === "question" &&
        ["missing", "unpracticed"].includes(questionState)
          ? questionState
          : undefined,
      deleted: trash,
    }),
    enabled: q === search,
  });
  const detailQuery = useQuery(
    contentQuery(kind === "question" && item ? String(item) : undefined),
  );
  const waitingForResults = q !== search || query.isPending;
  const remember = useCollectionScroll(!waitingForResults && !!query.data);
  const openEditor = (id: number) =>
    nav(
      withReturnTo(
        `/workspace/editor/${id}`,
        location.pathname + location.search,
      ),
      { state: remember() },
    );
  const cats = useQuery<PageResult<Category>>({
    queryKey: ["categories"],
    queryFn: () => api("/categories"),
  });
  const tags = useQuery({ queryKey: ["tags"], queryFn: () => api("/tags") });
  const categoryItems = cats.data?.items || [];
  const categoryOptions: { category: Category; depth: number }[] = [];
  function appendCategoryOptions(parentId: number | null, depth = 0) {
    for (const item of categoryItems.filter(
      (categoryItem) => (categoryItem.parent_id ?? null) === parentId,
    )) {
      categoryOptions.push({ category: item, depth });
      appendCategoryOptions(item.id, depth + 1);
    }
  }
  appendCategoryOptions(null);
  const visibleCategoryIds = new Set<number>();
  for (const categoryItem of categoryItems) {
    if (
      !categorySearch ||
      categoryItem.name
        .toLocaleLowerCase()
        .includes(categorySearch.toLocaleLowerCase())
    ) {
      let current: Category | undefined = categoryItem;
      while (current && !visibleCategoryIds.has(current.id)) {
        visibleCategoryIds.add(current.id);
        current = categoryItems.find(
          (candidate) => candidate.id === current?.parent_id,
        );
      }
    }
  }
  const visibleCategories = categoryItems.filter((categoryItem) =>
    visibleCategoryIds.has(categoryItem.id),
  );
  useEffect(() => {
    setSelected([]);
  }, [kind, filter, location.search]);
  useEffect(() => {
    setDetail((previous) => {
      if (!item) return null;
      // The list is a bounded summary; readers always load the complete record.
      if (!detailQuery.data) return previous?.id === item ? previous : null;
      return detailQuery.data.id === item ? detailQuery.data : null;
    });
  }, [item, detailQuery.data]);
  const list = query.data?.items || [];
  async function batch(
    action: string,
    changes?: Record<string, unknown>,
    republish = false,
  ) {
    try {
      await post("/content/batch", {
        ids: selected,
        action,
        changes,
        republish,
      });
      await invalidateContent(qc);
      toast("批量操作已保存");
      setSelected([]);
      setBatchOpen(false);
      setDeleteOpen(false);
      setRestoreOpen(false);
    } catch (e) {
      if (action === "restore") throw e;
      errorToast(e);
    }
  }
  async function favorite(c: Content) {
    try {
      await patch(`/content/${c.id}/personal`, { favorite: !c.favorite });
      await invalidatePersonal(qc);
      setDetail((previous) =>
        previous?.id === c.id
          ? { ...previous, favorite: !c.favorite }
          : previous,
      );
    } catch (e) {
      errorToast(e);
    }
  }
  const columns: ColumnDef<Content>[] = [
    {
      id: "selection",
      header: () => (
        <input
          type="checkbox"
          aria-label="选择全部内容"
          checked={!!list.length && selected.length === list.length}
          onChange={(e) =>
            setSelected(e.target.checked ? list.map((c) => c.id) : [])
          }
        />
      ),
      cell: ({ row }) => (
        <input
          type="checkbox"
          aria-label={`选择 ${row.original.title}`}
          checked={selected.includes(row.original.id)}
          onChange={(e) =>
            setSelected((s) =>
              e.target.checked
                ? [...s, row.original.id]
                : s.filter((id) => id !== row.original.id),
            )
          }
        />
      ),
    },
    {
      accessorKey: "title",
      header: "标题",
      cell: ({ row }) => (
        <button
          className="content-title-cell"
          onClick={() =>
            kind === "question"
              ? change("item", row.original.id)
              : openEditor(row.original.id)
          }
        >
          <strong>
            {row.original.pinned && <Pin size={13} />} {row.original.title}
          </strong>
          <small>{row.original.tags?.join(" · ") || kindLabels[kind]}</small>
        </button>
      ),
    },
    {
      accessorKey: "status",
      header: "状态",
      cell: ({ row }) => (
        <Badge tone={row.original.status === "published" ? "green" : "neutral"}>
          {row.original.status === "published"
            ? "已发布"
            : row.original.status === "archived"
              ? "归档"
              : "草稿"}
        </Badge>
      ),
    },
    {
      accessorKey: "visibility",
      header: "权限",
      cell: ({ row }) => (
        <span className="muted">
          {row.original.visibility === "public" ? "公开" : "私有"}
        </span>
      ),
    },
    {
      accessorKey: "updated_at",
      header: "更新于",
      cell: ({ row }) => (
        <span className="muted">{dateLabel(row.original.updated_at)}</span>
      ),
    },
    {
      id: "actions",
      header: "",
      cell: ({ row }) => (
        <div className="row-actions">
          <IconButton
            label={row.original.favorite ? "取消收藏" : "收藏"}
            onClick={() => void favorite(row.original)}
          >
            <Star
              size={16}
              fill={row.original.favorite ? "currentColor" : "none"}
            />
          </IconButton>
          {!trash && kind !== "question" && (
            <IconButton
              label="阅读内容"
              onClick={() =>
                nav(
                  withReturnTo(
                    `/workspace/editor/${row.original.id}?view=read`,
                    location.pathname + location.search,
                  ),
                  {
                    state: remember(),
                  },
                )
              }
            >
              <BookOpen size={16} />
            </IconButton>
          )}
          <IconButton
            label="编辑内容"
            onClick={() => openEditor(row.original.id)}
          >
            <Edit3 size={16} />
          </IconButton>
        </div>
      ),
    },
  ];
  const table = useReactTable({
    data: list,
    columns,
    getCoreRowModel: getCoreRowModel(),
  });
  const settings = useQuery<Settings>({
    queryKey: ["settings"],
    queryFn: () => api("/settings"),
  });
  const title =
    filter === "favorite"
      ? "收藏夹"
      : filter === "wrong"
        ? "错题本"
        : settings.data?.page_titles?.[kindModules[kind]] ||
          (kind === "question" ? "个人题库" : kindLabels[kind]);
  const narrowed = !!(
    q ||
    category ||
    difficulty ||
    mastery ||
    frequency ||
    tag ||
    status ||
    visibility ||
    page > 1
  );
  const empty = trash
    ? { title: "回收站是空的", label: "返回列表", to: location.pathname }
    : narrowed
      ? { title: "没有匹配的内容", label: "清除筛选", to: location.pathname }
      : filter === "favorite"
        ? {
            title: "还没有收藏的题目",
            description: "在题库点亮星标，便可回到这里复习。",
            label: "浏览题库",
            to: "/workspace/content/question",
          }
        : filter === "wrong"
          ? {
              title: "还没有错题",
              description: "练习中评为“完全忘记”或“回答困难”的题目会进入这里。",
              label: "前往练习",
              to: "/workspace/practice",
            }
          : kind === "question"
            ? {
                title: "题库还是空的",
                label: "导入资料",
                to: "/workspace/import",
              }
            : {
                title: `还没有${kindLabels[kind]}`,
                label: `新建${kindLabels[kind]}`,
                to: `/workspace/new/${kind}`,
              };
  return (
    <>
      <PageHead
        title={title}
        description={filter ? undefined : kindDescriptions[kind]}
        actions={
          !filter && (
            <>
              <Button
                variant="secondary"
                onClick={() =>
                  download(
                    `/content/export?${params({ kind, category_id: category, format: "markdown" })}`,
                    `${kind}-export.zip`,
                  ).catch(errorToast)
                }
              >
                <Download size={16} />
                导出
              </Button>
              <Button asChild>
                <Link
                  to={withReturnTo(
                    `/workspace/new/${kind}`,
                    location.pathname + location.search,
                  )}
                  state={{
                    collection: location.pathname + location.search,
                    collectionKey: location.key,
                  }}
                  onClick={remember}
                >
                  <Plus size={16} />
                  新建{kind === "question" ? "题目" : kindLabels[kind]}
                </Link>
              </Button>
            </>
          )
        }
      />
      <div className="content-browser">
        <aside className={cn("knowledge-tree", !tree && "hidden")}>
          <div className="knowledge-tree-head">
            <strong>知识分类</strong>
            <IconButton label="隐藏分类" onClick={() => setTree(false)}>
              <PanelLeftClose size={15} />
            </IconButton>
          </div>
          <div className="search-field category-search">
            <Search size={14} />
            <input
              aria-label="搜索知识分类"
              placeholder="查找知识分类…"
              value={categorySearch}
              onChange={(event) => setCategorySearch(event.target.value)}
            />
          </div>
          <button
            className={cn("category-all", category === null && "active")}
            onClick={() => {
              change("category_id", null);
            }}
          >
            <BookOpen size={16} />
            全部内容
          </button>
          {visibleCategories
            .filter((c) => !c.parent_id)
            .map((c) => (
              <CategoryNode
                key={c.id}
                cat={c}
                all={visibleCategories}
                selected={category}
                onSelect={(id) => {
                  change("category_id", id);
                }}
              />
            ))}
          <Link to="/workspace/categories" className="manage-category">
            <Plus size={14} />
            管理分类与标签
          </Link>
          <p className="category-progress-caption">
            细线表示已标记掌握内容的比例。
          </p>
        </aside>
        <section className="content-results" aria-busy={waitingForResults}>
          <label className="responsive-category-filter">
            <span>分类筛选</span>
            <select
              aria-label="分类筛选"
              value={category ?? ""}
              onChange={(event) => {
                change("category_id", Number(event.target.value) || null);
              }}
            >
              <option value="">全部分类</option>
              {categoryOptions.map(({ category: option, depth }) => (
                <option key={option.id} value={option.id}>
                  {`${"— ".repeat(depth)}${option.name}`}
                </option>
              ))}
            </select>
          </label>
          <div className="list-toolbar">
            {!tree && (
              <IconButton label="显示分类" onClick={() => setTree(true)}>
                <PanelLeftOpen size={18} />
              </IconButton>
            )}
            <div className="search-field">
              <Search size={17} />
              <input
                aria-label="搜索内容"
                maxLength={200}
                value={q}
                placeholder="搜索题目、笔记或标签…"
                onChange={(e) => {
                  change("q", e.target.value);
                }}
              />
            </div>
            <select
              aria-label="排序方式"
              value={sort}
              onChange={(e) => change("sort", e.target.value)}
            >
              <option value="updated_at">最近更新</option>
              <option value="created_at">创建时间</option>
              <option value="title">标题排序</option>
              <option value="sort_order">自定义排序</option>
              <option value="difficulty">按难度递增</option>
              <option value="mastery">按熟练度递增</option>
              {kind === "question" && (
                <option value="frequency">按面试频率</option>
              )}
            </select>
          </div>
          <div className="filter-row">
            {kind === "question" && (
              <select
                aria-label="题目状态"
                value={questionState}
                onChange={(e) => change("question_state", e.target.value)}
              >
                <option value="">全部题目</option>
                <option value="unpracticed">未练习</option>
                <option value="missing">缺少参考答案</option>
              </select>
            )}
            {["question", "algorithm"].includes(kind) && (
              <select
                aria-label="熟练度筛选"
                value={mastery}
                onChange={(event) => {
                  change("mastery", event.target.value);
                }}
              >
                <option value="">所有熟练度</option>
                {masteryLabels.map((label, index) => (
                  <option key={index} value={index}>
                    {label}
                  </option>
                ))}
              </select>
            )}
            {kind === "question" && (
              <select
                aria-label="面试频率筛选"
                value={frequency}
                onChange={(event) => {
                  change("frequency", event.target.value);
                }}
              >
                <option value="">所有面试频率</option>
                {[1, 2, 3, 4, 5].map((value) => (
                  <option key={value} value={value}>
                    频率 {value}
                  </option>
                ))}
              </select>
            )}
            <select
              aria-label="标签筛选"
              value={tag}
              onChange={(event) => {
                change("tag", event.target.value);
              }}
            >
              <option value="">所有标签</option>
              {tags.data?.items?.map((item: any) => (
                <option key={item.id} value={item.name}>
                  {item.name}
                </option>
              ))}
            </select>
            <select
              aria-label="难度筛选"
              value={difficulty}
              onChange={(e) => {
                change("difficulty", e.target.value);
              }}
            >
              <option value="">所有难度</option>
              {Object.entries(difficultyLabels).map(([k, v]) => (
                <option key={k} value={k}>
                  {v}
                </option>
              ))}
            </select>
            <select
              aria-label="发布状态筛选"
              value={status}
              onChange={(e) => {
                change("status", e.target.value);
              }}
            >
              <option value="">所有状态</option>
              <option value="draft">草稿</option>
              <option value="published">已发布</option>
              <option value="archived">归档</option>
            </select>
            <select
              aria-label="权限筛选"
              value={visibility}
              onChange={(e) => {
                change("visibility", e.target.value);
              }}
            >
              <option value="">全部权限</option>
              <option value="private">私有</option>
              <option value="public">公开</option>
            </select>
            <button
              className={cn("filter-chip", trash && "active")}
              onClick={() => {
                change("deleted", !trash);
              }}
            >
              <Trash2 size={13} />
              回收站
            </button>
            <span className="muted filter-total">
              {query.data?.total || 0} 条
            </span>
          </div>
          {selected.length > 0 && (
            <div className="batch-toolbar">
              <span>已选 {selected.length} 条</span>
              {kind === "question" && !trash && (
                <Button
                  size="sm"
                  variant="secondary"
                  busy={generatingBatch}
                  onClick={async () => {
                    setGeneratingBatch(true);
                    try {
                      const result = await post<{ job_ids: number[] }>(
                        "/v2/generate",
                        { question_ids: selected },
                      );
                      toast(`已加入 ${result.job_ids.length} 个答案生成任务`);
                      setSelected([]);
                    } catch (e) {
                      errorToast(e);
                    } finally {
                      setGeneratingBatch(false);
                    }
                  }}
                >
                  批量生成 AI 答案
                </Button>
              )}
              <Button
                size="sm"
                variant="secondary"
                onClick={() => setBatchOpen(true)}
              >
                批量修改
              </Button>
              <Button
                size="sm"
                variant="ghost"
                onClick={() =>
                  trash ? setRestoreOpen(true) : setDeleteOpen(true)
                }
              >
                {trash ? "恢复所选" : "移至回收站"}
              </Button>
              <button onClick={() => setSelected([])}>取消选择</button>
            </div>
          )}
          {query.isLoading ? (
            <Loading />
          ) : query.isError ? (
            <ErrorState error={query.error} />
          ) : !list.length ? (
            <Empty
              title={empty.title}
              description={
                "description" in empty ? empty.description : undefined
              }
              action={
                <Button asChild variant="secondary">
                  <Link to={empty.to}>{empty.label}</Link>
                </Button>
              }
            />
          ) : kind === "question" ? (
            <div className="question-list" data-testid="question-list">
              {list.map((c) => (
                <div
                  key={c.id}
                  className={cn(
                    "question-row",
                    detail?.id === c.id && "selected",
                  )}
                >
                  <input
                    type="checkbox"
                    aria-label={`选择 ${c.title}`}
                    checked={selected.includes(c.id)}
                    onChange={(e) =>
                      setSelected((s) =>
                        e.target.checked
                          ? [...s, c.id]
                          : s.filter((id) => id !== c.id),
                      )
                    }
                  />
                  <button
                    className="question-open"
                    onClick={() => {
                      change("item", c.id);
                    }}
                  >
                    <span className="question-title">{c.title}</span>
                    <span className="question-meta">
                      <Badge
                        tone={c.difficulty === "hard" ? "amber" : "neutral"}
                      >
                        {difficultyLabels[c.difficulty || "easy"]}
                      </Badge>
                      <span>{masteryLabels[c.mastery || 0]}</span>
                      <span>{c.tags?.slice(0, 2).join(" · ")}</span>
                    </span>
                  </button>
                  <IconButton
                    label={c.favorite ? "取消收藏" : "收藏"}
                    onClick={() => void favorite(c)}
                  >
                    <Star
                      size={16}
                      fill={c.favorite ? "currentColor" : "none"}
                    />
                  </IconButton>
                </div>
              ))}
            </div>
          ) : (
            <div className="data-table-wrap">
              <table className="data-table collection-table">
                <thead>
                  {table.getHeaderGroups().map((h) => (
                    <tr key={h.id}>
                      {h.headers.map((header) => (
                        <th
                          key={header.id}
                          scope="col"
                          data-column={header.column.id}
                        >
                          {flexRender(
                            header.column.columnDef.header,
                            header.getContext(),
                          )}
                        </th>
                      ))}
                    </tr>
                  ))}
                </thead>
                <tbody>
                  {table.getRowModel().rows.map((row) => (
                    <tr key={row.id}>
                      {row.getVisibleCells().map((cell) => (
                        <td key={cell.id} data-column={cell.column.id}>
                          {flexRender(
                            cell.column.columnDef.cell,
                            cell.getContext(),
                          )}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          <div className="pagination">
            <Button
              variant="ghost"
              size="sm"
              disabled={waitingForResults || page === 1}
              onClick={() => change("page", page - 1)}
            >
              上一页
            </Button>
            <span>第 {page} 页</span>
            <Button
              variant="ghost"
              size="sm"
              disabled={
                waitingForResults || page * 30 >= (query.data?.total || 0)
              }
              onClick={() => change("page", page + 1)}
            >
              下一页
            </Button>
          </div>
        </section>
        {kind === "question" && item && !detail && (
          <aside className="question-detail">
            {detailQuery.isError ? (
              <ErrorState
                error={detailQuery.error}
                retry={() => void detailQuery.refetch()}
              />
            ) : (
              <Loading />
            )}
          </aside>
        )}
        {kind === "question" && detail && (
          <aside className="question-detail">
            <div className="question-detail-top">
              <Badge>{difficultyLabels[detail.difficulty || "easy"]}</Badge>
              <div>
                <Link
                  to={withReturnTo(
                    "/workspace/questions/" + detail.id,
                    location.pathname + location.search,
                  )}
                  onClick={remember}
                  state={{
                    collection: location.pathname + location.search,
                    collectionKey: location.key,
                    back: location.pathname + location.search,
                    ids: list.map((c) => c.id),
                    offset: (page - 1) * 30,
                    total: query.data?.total,
                  }}
                >
                  全屏查看
                </Link>
                <IconButton
                  label="编辑题目"
                  onClick={() => openEditor(detail.id)}
                >
                  <Edit3 size={16} />
                </IconButton>
                <IconButton
                  label="关闭题目详情"
                  onClick={() => change("item", null)}
                >
                  <X size={17} />
                </IconButton>
              </div>
            </div>
            <QuestionReader item={detail} />
            <div className="question-detail-foot">
              <small>掌握程度</small>
              <select
                aria-label="掌握程度"
                value={detail.mastery || 0}
                onChange={async (e) => {
                  try {
                    const mastery = Number(e.target.value);
                    await patch(`/content/${detail.id}/personal`, { mastery });
                    setDetail({ ...detail, mastery });
                    await invalidatePersonal(qc);
                  } catch (err) {
                    errorToast(err);
                  }
                }}
              >
                {masteryLabels.map((l, i) => (
                  <option value={i} key={l}>
                    {l}
                  </option>
                ))}
              </select>
              <Button
                size="sm"
                variant="secondary"
                onClick={() => nav(`/workspace/practice?question=${detail.id}`)}
              >
                练习这道题
              </Button>
            </div>
          </aside>
        )}
      </div>
      <RestoreContentDialog
        open={restoreOpen}
        onOpenChange={setRestoreOpen}
        label={`选中的 ${selected.length} 条内容`}
        canRepublish={
          selected.length > 0 &&
          selected.every((id) =>
            list.some(
              (row) =>
                row.id === id &&
                row.visibility === "public" &&
                row.status === "published",
            ),
          )
        }
        onRestore={async (republish) => {
          await batch("restore", undefined, republish);
        }}
      />
      <Modal open={batchOpen} onOpenChange={setBatchOpen} title="批量修改内容">
        <Field label="移动到分类">
          <select
            value={batchCategory}
            onChange={(e) => setBatchCategory(e.target.value)}
          >
            <option value="">保持原分类</option>
            {cats.data?.items?.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}
              </option>
            ))}
          </select>
        </Field>
        <Field label="公开权限">
          <select
            value={batchVisibility}
            onChange={(e) => setBatchVisibility(e.target.value)}
          >
            <option value="">保持原权限</option>
            <option value="private">私有</option>
            <option value="public">公开</option>
          </select>
        </Field>
        <Field label="替换标签（逗号分隔）">
          <input
            value={batchTags}
            onChange={(e) => setBatchTags(e.target.value)}
          />
        </Field>
        <Button
          onClick={() =>
            void batch("update", {
              ...(batchCategory ? { category_id: Number(batchCategory) } : {}),
              ...(batchVisibility ? { visibility: batchVisibility } : {}),
              ...(batchTags
                ? {
                    tags: batchTags
                      .split(/[,，]/)
                      .map((t) => t.trim())
                      .filter(Boolean),
                  }
                : {}),
            })
          }
        >
          应用到所选内容
        </Button>
      </Modal>
      <Modal
        open={deleteOpen}
        onOpenChange={setDeleteOpen}
        title="移至回收站？"
        description={`将移动 ${selected.length} 条内容。复习历史保留，可以恢复内容。`}
      >
        <div className="modal-actions">
          <Button variant="secondary" onClick={() => setDeleteOpen(false)}>
            取消
          </Button>
          <Button variant="danger" onClick={() => void batch("delete")}>
            确认移至回收站
          </Button>
        </div>
      </Modal>
    </>
  );
}
function blank(kind: Kind): Required<ContentInput> {
  return {
    kind,
    title: "",
    body: "",
    answer: "",
    oral_answer: "",
    explanation: "",
    followups: "",
    code: "",
    personal_notes: "",
    pitfalls: "",
    category_id: null,
    tags: [],
    difficulty: "easy",
    frequency: 3,
    source: "",
    visibility: "private",
    status: "draft",
    pinned: false,
    sort_order: 0,
    extra: {},
    attachment_ids: [],
  };
}
const questionFields = [
  ["body", "题目正文"],
  ["answer", "标准答案"],
  ["oral_answer", "口述答案"],
  ["explanation", "原理解释"],
  ["followups", "高频追问"],
  ["code", "代码示例"],
  ["personal_notes", "学习笔记"],
  ["pitfalls", "易错点"],
];
const interviewPrimaryFields = [
  ["questions", "实际提问"],
  ["my_answers", "我的回答"],
  ["weaknesses", "技术薄弱点"],
  ["next_steps", "后续改进计划"],
] as const;
const interviewDetailFields = [
  ["followups", "后续追问"],
  ["unanswered", "未回答的问题"],
  ["feedback", "面试反馈"],
  ["insights", "个人感悟"],
] as const;
export function ContentEditor() {
  const editorCache = useQueryClient();
  const loc = useLocation();
  const { id, kind: routeKind } = useParams();
  const nav = useNavigate(),
    [converting, setConverting] = useState(false),
    [tab, setTab] = useState("body"),
    [interviewDetailsChoice, setInterviewDetailsChoice] = useState<{
      recordKey: string;
      open: boolean;
    } | null>(null),
    [history, setHistory] = useState(false),
    [dossierOpen, setDossierOpen] = useState(loc.hash === "#project-dossier"),
    [preview, setPreview] = useState(
      new URLSearchParams(loc.search).get("view") === "read",
    ),
    [remove, setRemove] = useState(false),
    [restore, setRestore] = useState(false),
    [publishRequest, setPublishRequest] = useState(0),
    [convert, setConvert] = useState<"question" | "task" | "summary" | null>(
      null,
    ),
    [convertTitle, setConvertTitle] = useState(""),
    [convertBody, setConvertBody] = useState("");
  const fileInput = useRef<HTMLInputElement>(null);
  const { setFocus, focus } = useUI();
  const query = useQuery(contentQuery(id));
  const {
    draft,
    dirty,
    busy: saving,
    conflict,
    failed,
    savedAt,
    change,
    extra,
    save,
    adopt,
    privateCopy,
    reloadServer,
  } = useContentDraft(id, blank((routeKind || "note") as Kind), query.data);
  const kind = draft.kind as Kind,
    busy = saving || converting;
  const interviewRecordKey = id ? `content:${id}` : `new:${routeKind || kind}`;
  const hasInterviewDetails = interviewDetailFields.some(([field]) => {
    const value = draft.extra?.[field];
    return typeof value === "string" && value.trim().length > 0;
  });
  const interviewDetailsOpen =
    interviewDetailsChoice?.recordKey === interviewRecordKey
      ? interviewDetailsChoice.open
      : hasInterviewDetails;
  const cats = useQuery<PageResult<Category>>({
    queryKey: ["categories"],
    queryFn: () => api("/categories"),
  });
  const revisions = useQuery({
    queryKey: ["revisions", id],
    queryFn: () => api(`/content/${id}/revisions`),
    enabled: !!id && history,
  });
  const [outline, setOutline] = useState<HTMLDivElement | null>(null);
  const snapshotPath = "/v3/notebooks/notes/" + id + "/article";
  const snapshot = useQuery({
    queryKey: ["blog-snapshot", id],
    queryFn: () =>
      api<{ id: number; version: number; live: boolean } | null>(snapshotPath),
    enabled: !!id && ["note", "algorithm", "interview"].includes(kind),
    refetchOnMount: "always",
  });
  const source = (
    <MarkdownEditor
      value={draft[kind === "question" ? tab : "body"] || ""}
      onChange={(v) => change(kind === "question" ? tab : "body", v)}
      label={
        kind === "question"
          ? questionFields.find((f) => f[0] === tab)?.[1]
          : "Markdown 正文"
      }
      onSave={() => void save()}
      noteScope={
        id && kind === "note"
          ? {
              id: Number(id),
              version: draft.version,
              saved: !busy && !dirty && !conflict,
            }
          : undefined
      }
      minHeight="420px"
    />
  );
  async function attach(file: File) {
    try {
      const result = await upload(file);
      change("attachment_ids", [...draft.attachment_ids, result.id]);
      toast("附件已关联，保存后生效");
    } catch (e) {
      errorToast(e);
    }
  }
  async function convertAction() {
    if (!id || busy) return;
    if (dirty && !(await save())) return;
    setConverting(true);
    try {
      const path =
        convert === "question"
          ? "convert-question"
          : convert === "task"
            ? "create-task"
            : "publish-summary";
      const result = await post(`/interviews/${id}/${path}`, {
        title: convertTitle,
        body: convertBody,
        category_id: draft.category_id,
      });
      const current = await api<Content>(`/content/${id}`);
      adopt(current);
      await refresh();
      toast("已创建并建立关联");
      setConvert(null);
      if (convert !== "task") nav(`/workspace/editor/${result.id}`);
    } catch (e) {
      errorToast(e);
    } finally {
      setConverting(false);
    }
  }
  if (id && query.isLoading) return <Loading />;
  if (id && query.isError) return <ErrorState error={query.error} />;
  return (
    <div className={cn("content-editor-page", preview && "content-read-mode")}>
      <div className="editor-page-head">
        <Link
          {...collectionBack(
            loc.state,
            `/workspace/content/${kind}`,
            loc.search,
          )}
          className="back-link"
        >
          {kindLabels[kind]}
        </Link>
        <div className="editor-save-status">
          {busy ? (
            <span>保存中…</span>
          ) : failed ? (
            <span role="status">保存失败，可重试</span>
          ) : dirty ? (
            <span className="unsaved-dot">尚未保存</span>
          ) : savedAt ? (
            <span>
              <Check size={14} />
              已保存 {savedAt}
            </span>
          ) : (
            <span>{preview ? "阅读视图" : "Markdown 编辑器"}</span>
          )}
        </div>
        <div className="editor-head-actions">
          <IconButton
            label={focus ? "退出专注" : "专注编辑"}
            onClick={() => setFocus(!focus)}
          >
            <BookOpen size={17} />
          </IconButton>
          {!preview && (
            <IconButton label="预览内容" onClick={() => setPreview(true)}>
              <Eye size={17} />
            </IconButton>
          )}
          {id && (
            <>
              {["note", "algorithm", "interview"].includes(kind) && (
                <Button
                  variant="secondary"
                  disabled={
                    busy ||
                    dirty ||
                    !!conflict ||
                    snapshot.isFetching ||
                    snapshot.isError
                  }
                  onClick={async () => {
                    try {
                      if (
                        snapshot.data &&
                        !window.confirm(
                          snapshot.data.live
                            ? "将用当前笔记的标题和全文更新已发布文章，访客可能立即看到新内容。确认重新发布？"
                            : "用当前笔记的标题和全文替换文章？原版本将保留。",
                        )
                      )
                        return;
                      const article = await post<{ id: number }>(
                        "/v3/notebooks/notes/" + id + "/article",
                        {
                          version: draft.version,
                          article_version: snapshot.data?.version,
                          replace_published: snapshot.data?.live,
                        },
                      );
                      await refresh(
                        "blog-snapshot",
                        "content-detail",
                        "public-content",
                        "article-index",
                        "public-detail",
                        "home-content",
                      );
                      toast(
                        snapshot.data
                          ? "文章已更新"
                          : "已创建独立私有文章，请检查正文与图片后再发布",
                      );
                      nav("/workspace/editor/" + article.id);
                    } catch (e) {
                      errorToast(e);
                    }
                  }}
                >
                  {snapshot.data?.live
                    ? "重新发布文章"
                    : snapshot.data
                      ? "更新博客草稿"
                      : "另存博客草稿"}
                </Button>
              )}
              <IconButton label="历史版本" onClick={() => setHistory(true)}>
                <History size={17} />
              </IconButton>
              <IconButton
                label="导出 Markdown"
                onClick={() =>
                  download(`/content/${id}/export`, `${draft.title}.md`).catch(
                    errorToast,
                  )
                }
              >
                <Download size={17} />
              </IconButton>
              <IconButton
                label="复制内容"
                onClick={async () => {
                  try {
                    const c = await post(`/content/${id}/duplicate`);
                    nav(`/workspace/editor/${c.id}`);
                    toast("副本已创建");
                  } catch (e) {
                    errorToast(e);
                  }
                }}
              >
                <Copy size={17} />
              </IconButton>
            </>
          )}
          {preview ? (
            <Button onClick={() => setPreview(false)}>
              <Edit3 size={16} />
              返回编辑
            </Button>
          ) : (
            <Button
              busy={busy}
              disabled={!draft.title.trim() || conflict}
              onClick={() => void save()}
            >
              <Save size={16} />
              保存
            </Button>
          )}
        </div>
      </div>
      {conflict && (
        <section role="alert" className="panel">
          <h2>有更新的服务器版本</h2>
          <p>
            已暂停自动保存。可以将当前修改另存为私有草稿，或丢弃本机修改并加载服务器版本。
          </p>
          <Button variant="secondary" onClick={privateCopy}>
            另存为私有草稿
          </Button>
          <Button variant="ghost" onClick={() => void reloadServer()}>
            放弃本机修改并载入
          </Button>
        </section>
      )}
      {kind === "project" && (
        <nav className="project-context-nav" aria-label="当前项目">
          <a href="#project-description">项目介绍</a>
          {id && (
            <a href="#project-dossier" onClick={() => setDossierOpen(true)}>
              技术档案与相关题目
            </a>
          )}
          <a href="#project-media" onClick={() => setPreview(false)}>
            图片与附件
          </a>
          {id && (
            <button
              type="button"
              disabled={busy || conflict}
              onClick={() => setPublishRequest((value) => value + 1)}
            >
              公开检查与预览
            </button>
          )}
        </nav>
      )}
      <div className="editor-main-grid">
        <section
          className="editor-main"
          id={kind === "project" ? "project-description" : undefined}
        >
          {preview ? (
            <h1 className="private-reading-title">{draft.title || "未命名"}</h1>
          ) : (
            <input
              className="title-input"
              aria-label="标题"
              placeholder={
                kind === "question" ? "写下你的问题…" : "为这篇记录起一个标题…"
              }
              value={draft.title}
              onChange={(e) => change("title", e.target.value)}
              maxLength={300}
            />
          )}
          <div className="editor-content-meta">
            <Badge>{kindLabels[kind]}</Badge>
            <span>
              {draft.visibility === "private" ? "仅自己可见" : "公开内容"}
            </span>
            {draft.updated_at && (
              <span>更新于 {dateLabel(draft.updated_at)}</span>
            )}
          </div>
          {kind === "question" && (
            <Tabs
              group="question-editor"
              value={tab}
              onChange={setTab}
              items={questionFields.map(([value, label]) => ({ value, label }))}
            />
          )}{" "}
          <div
            {...(kind === "question" ? tabPanel("question-editor", tab) : {})}
          >
            {preview ? (
              kind === "question" ? (
                <Markdown content={draft[tab] || ""} toc />
              ) : (
                <div className="content-reading">
                  <ContentReading
                    privateView
                    content={{
                      ...draft,
                      kind,
                      title: draft.title,
                      body: draft.body,
                      extra: draft.extra,
                    }}
                  />
                </div>
              )
            ) : ["note", "algorithm", "interview", "article"].includes(kind) ? (
              <Suspense fallback={<Loading />}>
                <DocumentEditor
                  outline={outline}
                  images={draft.extra.image_layout}
                  setImages={(v) => extra("image_layout", v)}
                  key={id || "new"}
                  value={draft.body || ""}
                  change={(v) => change("body", v)}
                  save={() => void save()}
                  source={source}
                />
              </Suspense>
            ) : (
              source
            )}
          </div>
          {!preview && kind === "algorithm" && (
            <section className="rich-module-fields">
              <div className="panel-head">
                <h2>解法与复杂度</h2>
                <Button
                  size="sm"
                  variant="secondary"
                  onClick={() =>
                    extra("solutions", [
                      ...(draft.extra.solutions || []),
                      {
                        title: "新解法",
                        language: "cpp",
                        approach: "",
                        code: "",
                        time_complexity: "",
                        space_complexity: "",
                      },
                    ])
                  }
                >
                  <Plus size={15} />
                  添加解法
                </Button>
              </div>
              {(draft.extra.solutions || []).map((solution: any, i: number) => {
                function setSolution(k: string, v: any) {
                  const solutions = [...draft.extra.solutions];
                  solutions[i] = { ...solutions[i], [k]: v };
                  extra("solutions", solutions);
                }
                return (
                  <div className="solution-editor" key={i}>
                    <div className="form-row">
                      <Field label={`解法 ${i + 1} 名称`}>
                        <input
                          value={solution.title}
                          onChange={(e) => setSolution("title", e.target.value)}
                        />
                      </Field>
                      <Field label="代码语言">
                        <select
                          value={solution.language}
                          onChange={(e) =>
                            setSolution("language", e.target.value)
                          }
                        >
                          <option value="cpp">C++</option>
                          <option value="python">Python</option>
                          <option value="javascript">JavaScript</option>
                          <option value="rust">Rust</option>
                          <option value="java">Java</option>
                        </select>
                      </Field>
                      <IconButton
                        label="删除解法"
                        onClick={() =>
                          extra(
                            "solutions",
                            draft.extra.solutions.filter(
                              (_: any, j: number) => j !== i,
                            ),
                          )
                        }
                      >
                        <Trash2 size={16} />
                      </IconButton>
                    </div>
                    <Field label="解题思路">
                      <textarea
                        rows={4}
                        value={solution.approach}
                        onChange={(e) =>
                          setSolution("approach", e.target.value)
                        }
                      />
                    </Field>
                    <Field label="代码">
                      <textarea
                        className="code-textarea"
                        rows={8}
                        value={solution.code}
                        onChange={(e) => setSolution("code", e.target.value)}
                      />
                    </Field>
                    <div className="form-row">
                      <Field label="时间复杂度">
                        <input
                          value={solution.time_complexity}
                          onChange={(e) =>
                            setSolution("time_complexity", e.target.value)
                          }
                        />
                      </Field>
                      <Field label="空间复杂度">
                        <input
                          value={solution.space_complexity}
                          onChange={(e) =>
                            setSolution("space_complexity", e.target.value)
                          }
                        />
                      </Field>
                    </div>
                  </div>
                );
              })}
              {[
                ["boundaries", "边界条件与常见错误"],
                ["insights", "学习感悟与总结"],
                ["optimization", "优化方向"],
              ].map(([k, l]) => (
                <Field key={k} label={l}>
                  <MarkdownEditor
                    compact
                    value={draft.extra[k] || ""}
                    onChange={(v) => extra(k, v)}
                    minHeight="130px"
                  />
                </Field>
              ))}
            </section>
          )}
          {!preview && kind === "interview" && !draft.is_published_summary && (
            <section className="rich-module-fields">
              <div className="panel-head">
                <h2>面试复盘</h2>
                {id && (
                  <div className="row-actions">
                    <Button
                      variant="secondary"
                      size="sm"
                      onClick={() => {
                        setConvert("question");
                        setConvertTitle("");
                        setConvertBody(draft.extra.questions || "");
                      }}
                    >
                      转为八股题目
                    </Button>
                    <Button
                      variant="secondary"
                      size="sm"
                      onClick={() => {
                        setConvert("task");
                        setConvertTitle("");
                        setConvertBody(draft.extra.weaknesses || "");
                      }}
                    >
                      创建学习任务
                    </Button>
                  </div>
                )}
              </div>
              <RelatedQuestionPicker
                ids={draft.extra.related_question_ids || []}
                onChange={(ids) => extra("related_question_ids", ids)}
                disabled={busy}
              />
              {interviewPrimaryFields.map(([k, l]) => (
                <Field key={k} label={l}>
                  <MarkdownEditor
                    compact
                    label={l}
                    value={draft.extra[k] || ""}
                    onChange={(v) => extra(k, v)}
                    minHeight="130px"
                  />
                </Field>
              ))}
              <details
                key={interviewRecordKey}
                className="interview-extra-details"
                open={interviewDetailsOpen}
                onToggle={(event) =>
                  setInterviewDetailsChoice({
                    recordKey: interviewRecordKey,
                    open: event.currentTarget.open,
                  })
                }
              >
                <summary>更多面试细节</summary>
                {interviewDetailFields.map(([k, l]) => (
                  <Field key={k} label={l}>
                    <MarkdownEditor
                      compact
                      label={l}
                      value={draft.extra[k] || ""}
                      onChange={(v) => extra(k, v)}
                      minHeight="130px"
                    />
                  </Field>
                ))}
              </details>
              {id && (
                <Button
                  variant="secondary"
                  onClick={() => {
                    setConvert("summary");
                    setConvertTitle("");
                    setConvertBody("");
                  }}
                >
                  整理为独立公开经验
                </Button>
              )}
              <p className="form-hint">
                面试原始记录保持私有。公开经验单独编辑，只包含主动填写的标题与正文。
              </p>
            </section>
          )}
          {kind === "project" && !preview && (
            <div id="project-media">
              <ProjectMediaPicker
                cover={draft.extra.cover || ""}
                images={draft.extra.images || []}
                onChangeCover={(url) => extra("cover", url)}
                onChangeImages={(images) => extra("images", images)}
                disabled={busy}
              />
            </div>
          )}
          {id && kind === "project" && (
            <details
              className="private-project-dossier"
              id="project-dossier"
              open={dossierOpen}
              onToggle={(e) => setDossierOpen(e.currentTarget.open)}
            >
              <summary>私有项目档案与证据</summary>
              {dossierOpen && (
                <Suspense fallback={<Loading />}>
                  <Dossier pid={Number(id)} />
                </Suspense>
              )}
            </details>
          )}
          <ContentRelations
            extra={draft.extra || {}}
            allowReview={kind === "interview" && !draft.is_published_summary}
          />
          {id && <KnowledgeLinks key={id} contentId={Number(id)} />}
        </section>
        <aside className="editor-properties">
          <div ref={setOutline} />
          <h3>内容设置</h3>
          {id &&
            !draft.deleted_at &&
            kind !== "note" &&
            (kind !== "interview" || draft.is_published_summary) && (
              <PublicationPanel
                contentId={Number(id)}
                version={draft.version}
                dirty={dirty}
                busy={busy || conflict}
                request={publishRequest}
                prepare={async () => {
                  const saved = dirty
                    ? await save(false, true)
                    : await api<Content>(`/content/${id}`);
                  if (saved)
                    editorCache.setQueryData(
                      ["content-detail", String(id)],
                      saved,
                    );
                  return saved;
                }}
                onChangeContent={adopt}
              />
            )}
          {kind === "note" && (
            <p className="form-hint">
              笔记保留私有，使用“另存博客草稿”创建独立公开版本。已有公开笔记保留历史链接。
            </p>
          )}
          <Field label="发布状态">
            <select
              value={draft.status}
              onChange={(e) => {
                if (
                  e.target.value === "published" &&
                  draft.visibility === "public" &&
                  kind !== "note"
                )
                  setPublishRequest((value) => value + 1);
                else change("status", e.target.value);
              }}
            >
              <option value="draft">草稿</option>
              <option value="published">已发布</option>
              <option value="archived">归档</option>
            </select>
          </Field>
          <Field label="公开权限">
            <select
              value={draft.visibility}
              disabled={kind === "interview" && !draft.is_published_summary}
              onChange={(e) => {
                if (
                  e.target.value === "public" &&
                  draft.status === "published" &&
                  kind !== "note"
                )
                  setPublishRequest((value) => value + 1);
                else change("visibility", e.target.value);
              }}
            >
              <option value="private">私有</option>
              <option
                value="public"
                disabled={
                  !id ||
                  (kind === "note" && query.data?.visibility !== "public")
                }
              >
                公开
              </option>
            </select>
          </Field>
          {!id && (
            <p className="form-hint">
              保存草稿后，可检查图片与附件并公开发布。
            </p>
          )}
          <Field label="所属分类">
            <select
              value={draft.category_id || ""}
              onChange={(e) =>
                change(
                  "category_id",
                  e.target.value ? Number(e.target.value) : null,
                )
              }
            >
              <option value="">未分类</option>
              {cats.data?.items.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                </option>
              ))}
            </select>
          </Field>
          <Field label="标签" hint="多个标签用逗号分隔">
            <DelimitedInput
              value={draft.tags || []}
              onChange={(tags) => change("tags", tags)}
            />
          </Field>
          {["question", "algorithm"].includes(kind) && (
            <Field label="难度">
              <select
                value={draft.difficulty}
                onChange={(e) => change("difficulty", e.target.value)}
              >
                {Object.entries(difficultyLabels).map(([k, v]) => (
                  <option key={k} value={k}>
                    {v}
                  </option>
                ))}
              </select>
            </Field>
          )}
          {kind === "question" && (
            <>
              <Field label="面试频率">
                <select
                  value={draft.frequency}
                  onChange={(e) => change("frequency", Number(e.target.value))}
                >
                  {[1, 2, 3, 4, 5].map((n) => (
                    <option key={n} value={n}>
                      {n} · {n === 5 ? "非常高频" : n === 1 ? "较少" : "常见"}
                    </option>
                  ))}
                </select>
              </Field>
              <Field label="来源页码">
                <input
                  type="number"
                  min="1"
                  value={draft.extra.source_page || ""}
                  onChange={(e) =>
                    extra("source_page", Number(e.target.value) || null)
                  }
                />
              </Field>
              <Field label="关联知识 ID" hint="多个题目或笔记 ID 用逗号分隔">
                <DelimitedInput
                  numeric
                  value={draft.extra.related_ids || []}
                  onChange={(ids) => extra("related_ids", ids)}
                />
              </Field>
            </>
          )}
          {kind === "article" && (
            <>
              <Field label="文章摘要">
                <textarea
                  maxLength={600}
                  value={draft.extra.summary || ""}
                  onChange={(e) => extra("summary", e.target.value)}
                />
              </Field>
              <Field
                label="封面图片"
                hint="公开展示前请在附件管理中核对图片权限"
              >
                <input
                  type="file"
                  accept="image/png,image/jpeg,image/webp"
                  onChange={async (e) => {
                    const file = e.target.files?.[0];
                    if (file)
                      try {
                        const a = await upload(file);
                        extra("cover", "/api/files/" + a.id + "/download");
                      } catch (error) {
                        errorToast(error);
                      }
                  }}
                />
              </Field>
              {draft.extra.cover && (
                <Button variant="ghost" onClick={() => extra("cover", "")}>
                  移除封面
                </Button>
              )}
            </>
          )}
          <Field label="资料来源">
            <input
              value={draft.source || ""}
              onChange={(e) => change("source", e.target.value)}
              placeholder="资料名称或链接"
            />
          </Field>
          {kind === "project" &&
            [
              ["github_url", "GitHub 链接"],
              ["demo_url", "在线体验链接"],
              ["project_status", "项目状态"],
              ["tech_stack", "技术栈"],
            ].map(([k, l]) => (
              <Field label={l} key={k}>
                {k === "tech_stack" ? (
                  <DelimitedInput
                    value={draft.extra[k] || []}
                    onChange={(items) => extra(k, items)}
                  />
                ) : (
                  <input
                    value={draft.extra[k] || ""}
                    onChange={(e) => extra(k, e.target.value)}
                  />
                )}
              </Field>
            ))}
          {kind === "project" && (
            <>
              <Field
                label="项目摘要"
                hint="用于首页和项目列表，简要说明项目解决的问题。"
              >
                <textarea
                  rows={4}
                  maxLength={600}
                  value={draft.extra.summary || ""}
                  onChange={(e) => extra("summary", e.target.value)}
                />
              </Field>
            </>
          )}
          {kind === "algorithm" &&
            [
              ["problem_url", "题目链接"],
              ["problem_number", "题目编号"],
            ].map(([k, l]) => (
              <Field label={l} key={k}>
                <input
                  value={draft.extra[k] || ""}
                  onChange={(e) => extra(k, e.target.value)}
                />
              </Field>
            ))}
          {kind === "interview" &&
            !draft.is_published_summary &&
            [
              ["company", "公司名称"],
              ["position", "应聘岗位"],
              ["date", "面试日期"],
              ["round", "面试轮次"],
              ["format", "面试形式"],
              ["result", "面试结果"],
            ].map(([k, l]) => (
              <Field label={l} key={k}>
                <input
                  type={k === "date" ? "date" : "text"}
                  value={draft.extra[k] || ""}
                  onChange={(e) => extra(k, e.target.value)}
                />
              </Field>
            ))}
          <label className="checkbox-field">
            <input
              type="checkbox"
              checked={draft.pinned}
              onChange={(e) => change("pinned", e.target.checked)}
            />
            置顶展示
          </label>
          <Field label="排序值">
            <input
              type="number"
              value={draft.sort_order || 0}
              onChange={(e) => change("sort_order", Number(e.target.value))}
            />
          </Field>
          <div className="property-divider" />
          <h3>关联附件</h3>
          {draft.attachment_ids?.map((aid: number) => (
            <div className="attachment-row" key={aid}>
              <a
                href={`/api/files/${aid}/download`}
                target="_blank"
                rel="noreferrer"
              >
                <FileText size={14} />
                附件 #{aid}
              </a>
              <IconButton
                label="取消关联附件"
                onClick={() =>
                  change(
                    "attachment_ids",
                    draft.attachment_ids.filter((a: number) => a !== aid),
                  )
                }
              >
                <X size={13} />
              </IconButton>
            </div>
          ))}
          <input
            type="file"
            hidden
            ref={fileInput}
            accept=".pdf,.png,.jpg,.jpeg,.webp,.md,.txt"
            onChange={(e) =>
              e.target.files?.[0] && void attach(e.target.files[0])
            }
          />
          <Button
            variant="secondary"
            size="sm"
            onClick={() => fileInput.current?.click()}
          >
            <Upload size={14} />
            上传附件
          </Button>
          {id && (
            <>
              <div className="property-divider" />
              {draft.deleted_at ? (
                <>
                  <Button
                    variant="secondary"
                    size="sm"
                    onClick={() => setRestore(true)}
                  >
                    从回收站恢复
                  </Button>
                  <Button
                    variant="danger"
                    size="sm"
                    onClick={() => setRemove(true)}
                  >
                    永久删除
                  </Button>
                </>
              ) : (
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={() => setRemove(true)}
                >
                  <Trash2 size={14} />
                  移至回收站
                </Button>
              )}
            </>
          )}
        </aside>
      </div>
      <RestoreContentDialog
        open={restore}
        onOpenChange={setRestore}
        label={`“${draft.title}”`}
        canRepublish={
          draft.visibility === "public" && draft.status === "published"
        }
        onRestore={async (republish) => {
          const restored = await post<Content>(`/content/${id}/restore-trash`, {
            republish,
          });
          adopt(restored);
          await refresh();
          toast(republish ? "内容已恢复并重新公开" : "内容已恢复为私有草稿");
          const back = collectionBack(
            loc.state,
            `/workspace/content/${kind}`,
            loc.search,
          );
          nav(back.to, { state: back.state });
        }}
      />
      <Modal open={history} onOpenChange={setHistory} title="历史版本" wide>
        <div className="revision-list">
          {revisions.isLoading ? (
            <Loading />
          ) : revisions.isError ? (
            <ErrorState
              error={revisions.error}
              retry={() => void revisions.refetch()}
            />
          ) : !revisions.data?.items.length ? (
            <p>还没有可恢复的历史版本。</p>
          ) : (
            (revisions.data?.items || []).map((r: any) => (
              <div className="revision-row" key={r.id}>
                <div>
                  <strong>历史快照 #{r.id}</strong>
                  <small>{dateLabel(r.created_at, true)}</small>
                  <p>
                    {r.title ||
                      r.snapshot?.title ||
                      r.data?.title ||
                      draft.title}
                  </p>
                </div>
                <Button
                  variant="secondary"
                  size="sm"
                  disabled={dirty || busy || conflict}
                  onClick={async () => {
                    try {
                      const c = await post(
                        `/content/${id}/restore/${r.id}?expected_version=${draft.version}`,
                      );
                      adopt(c);
                      setHistory(false);
                      await refresh();
                      toast(
                        ["历史版本已恢复", ...(c.restore_warnings || [])].join(
                          " · ",
                        ),
                      );
                    } catch (e) {
                      errorToast(e);
                    }
                  }}
                >
                  {dirty ? "先保存当前修改" : "恢复此版本"}
                </Button>
                <RevisionChanges previous={r.snapshot} current={draft} />
              </div>
            ))
          )}
        </div>
      </Modal>
      <Modal
        open={remove}
        onOpenChange={setRemove}
        title={draft.deleted_at ? "永久删除内容？" : "移至回收站？"}
        description={
          draft.deleted_at
            ? "永久删除后无法恢复，请确认已备份。"
            : "内容会从公开页面和复习队列移除，历史记录保留。"
        }
      >
        <div className="modal-actions">
          <Button variant="secondary" onClick={() => setRemove(false)}>
            取消
          </Button>
          <Button
            variant="danger"
            onClick={async () => {
              try {
                await del(
                  `/content/${id}${draft.deleted_at ? "/purge?confirm=true" : ""}`,
                );
                await refresh();
                const back = collectionBack(
                  loc.state,
                  `/workspace/content/${kind}`,
                  loc.search,
                );
                nav(back.to, { state: back.state });
                toast(draft.deleted_at ? "内容已永久删除" : "内容已移至回收站");
              } catch (e) {
                errorToast(e);
              }
            }}
          >
            {draft.deleted_at ? "确认永久删除" : "确认移至回收站"}
          </Button>
        </div>
      </Modal>
      <Modal
        open={!!convert}
        onOpenChange={(v) => !v && !busy && setConvert(null)}
        title={
          convert === "question"
            ? "转换为八股题目"
            : convert === "task"
              ? "创建关联学习任务"
              : "整理公开经验"
        }
        wide
      >
        <Field label="新内容标题">
          <input
            value={convertTitle}
            onChange={(e) => setConvertTitle(e.target.value)}
          />
        </Field>
        <MarkdownEditor value={convertBody} onChange={setConvertBody} compact />
        <Button
          busy={busy}
          disabled={
            !convertTitle.trim() ||
            (convert === "summary" && !convertBody.trim())
          }
          onClick={() => void convertAction()}
        >
          确认创建
        </Button>
      </Modal>
    </div>
  );
}
