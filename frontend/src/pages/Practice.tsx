import { InterviewCoach } from "../components/InterviewCoach";
import { useState, useEffect, useRef, useCallback } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { AnimatePresence, motion } from "motion/react";
import {
  Layers,
  Play,
  Check,
  Pause,
  History,
  CalendarDays,
} from "lucide-react";
import { api, ApiError, post, patch, refresh } from "../lib/api";
import { clearDraft, readDraft, writeDraft } from "../lib/privateDrafts";
import { errorToast, toast, useUI } from "../lib/store";
import { dateLabel, zonedInput, zonedToISO } from "../lib/hooks";
import {
  Button,
  IconButton,
  PageHead,
  Badge,
  Modal,
  Field,
  Empty,
  Loading,
  ErrorState,
  Tabs,
  tabPanel,
  cn,
} from "../components/ui";
import { AnswerLibrary } from "../components/AnswerLibrary";
import { Markdown } from "../components/markdown/Renderer";
import { MarkdownEditor } from "../components/markdown/Editor";
import {
  difficultyLabels,
  type Content,
  type Category,
  type PageResult,
} from "../lib/types";
const modes = [
  { id: "recall", name: "主动回忆", desc: "先回答，再对照答案" },
  { id: "random", name: "随机刷题", desc: "随机抽取，不重复出题" },
  { id: "sequential", name: "顺序学习", desc: "沿着知识体系向前" },
  { id: "focus", name: "专注模式", desc: "只留下问题与思考" },
  { id: "selftest", name: "面试自测", desc: "自主作答，自我评价" },
];
const ratings = ["完全忘记", "回答困难", "基本掌握", "熟练掌握"];
export function PracticePage() {
  const [search, setSearch] = useSearchParams();
  const [quotas, setQuotas] = useState<Record<number, number>>({}),
    [byCategory, setByCategory] = useState(false),
    [order, setOrder] = useState("default"),
    [clock, setClock] = useState("none"),
    [seconds, setSeconds] = useState(1800),
    [response, setResponse] = useState("write"),
    [all, setAll] = useState(false);
  const presets = useQuery({
    queryKey: ["practice-presets"],
    enabled: !search.has("session"),
    queryFn: () =>
      api<{ id: number; name: string; options: Record<string, any> }[]>(
        "/v3/practice/presets",
      ),
  });
  const [categorySearch, setCategorySearch] = useState("");
  const [showAllCategories, setShowAllCategories] = useState(false);
  const [savingPersonal, setSavingPersonal] = useState(false);
  const sessionId = search.get("session");
  const [projectId, setProjectId] = useState(
    Number(search.get("project")) || 0,
  );
  const [projectAnswer, setProjectAnswer] = useState("any");
  const projects = useQuery<PageResult<Content>>({
    queryKey: ["practice-projects"],
    queryFn: () => api("/content?kind=project&page_size=200"),
    enabled: !sessionId,
  });
  const selectedQuestion = Number(search.get("question")) || null;
  const { setFocus } = useUI();
  const [mode, setMode] = useState("recall"),
    [selectedCats, setSelectedCats] = useState<number[]>([]),
    [limit, setLimit] = useState(10),
    [difficulty, setDifficulty] = useState(""),
    [frequency, setFrequency] = useState(""),
    [tags, setTags] = useState(""),
    [filters, setFilters] = useState<Record<string, boolean>>({}),
    [busy, setBusy] = useState(false),
    [revealed, setRevealed] = useState(false),
    [ownAnswer, setOwnAnswer] = useState(""),
    [answerStatus, setAnswerStatus] = useState("已保存"),
    [feedback, setFeedback] = useState<any>(null);
  const start = useRef(Date.now()),
    loadedQuestion = useRef<string | null>(null),
    lastSavedAnswer = useRef(""),
    baseDuration = useRef(0),
    saveQueue = useRef<Promise<unknown>>(Promise.resolve());
  const savedAnswers = useRef(new Map<string, string>());
  const persistAnswer = useCallback(
    (session: string, payload: Record<string, unknown>) => {
      const request = saveQueue.current
        .catch(() => undefined)
        .then(async () => {
          const key = session + ":" + payload.content_id;
          const result = await post("/practice/" + session + "/answer", {
            ...payload,
            expected_answer: savedAnswers.current.get(key) ?? "",
          });
          savedAnswers.current.set(key, result.answer.answer);
          return result;
        });
      saveQueue.current = request;
      return request;
    },
    [],
  );
  const cats = useQuery<PageResult<Category>>({
    queryKey: ["categories"],
    queryFn: () => api("/categories"),
  });
  const sessions = useQuery({
    queryKey: ["practice-list"],
    queryFn: () => api("/practice"),
    enabled: !sessionId,
  });
  const active = useQuery({
    queryKey: ["practice", sessionId],
    queryFn: () => api(`/practice/${sessionId}`),
    enabled: !!sessionId,
  });
  const s = active.data;
  const position = s?.position || 0,
    questions: Content[] = s?.questions || [],
    question = questions[position];
  const existing = s?.answers?.find((a: any) => a.content_id === question?.id);
  useEffect(() => {
    if (question && loadedQuestion.current !== `${sessionId}:${question.id}`) {
      loadedQuestion.current = `${sessionId}:${question.id}`;
      lastSavedAnswer.current = existing?.answer || "";
      savedAnswers.current.set(loadedQuestion.current, lastSavedAnswer.current);
      baseDuration.current = existing?.duration_seconds || 0;
      setOwnAnswer(existing?.answer || "");
      setAnswerStatus("已保存");
      setRevealed(s?.filters?.response === "read");
      setFeedback(
        existing?.rating
          ? { rating: existing.rating, due: question.review_due }
          : null,
      );
      start.current = Date.now();
    }
  }, [question, existing, sessionId, s?.filters?.response]);
  const latestDraft = useRef({
    sessionId,
    questionId: question?.id,
    ownAnswer,
    rated: !!feedback,
    completed: s?.status === "completed",
  });
  latestDraft.current = {
    sessionId,
    questionId: question?.id,
    ownAnswer,
    rated: !!feedback,
    completed: s?.status === "completed",
  };
  const elapsed = () =>
    Math.min(
      14400,
      baseDuration.current + Math.floor((Date.now() - start.current) / 1000),
    );
  useEffect(() => {
    if (
      !sessionId ||
      !question ||
      busy ||
      feedback ||
      s?.status === "completed" ||
      ownAnswer === lastSavedAnswer.current
    )
      return;
    setAnswerStatus("尚未保存");
    const questionId = question.id,
      key = `${sessionId}:${questionId}`;
    const timer = window.setTimeout(() => {
      setAnswerStatus("正在保存…");
      void persistAnswer(sessionId, {
        content_id: questionId,
        answer: ownAnswer,
        duration_seconds: Math.min(
          14400,
          baseDuration.current +
            Math.floor((Date.now() - start.current) / 1000),
        ),
      })
        .then(() => {
          if (loadedQuestion.current === key) {
            lastSavedAnswer.current = ownAnswer;
            setAnswerStatus(
              latestDraft.current.ownAnswer === ownAnswer
                ? "已自动保存"
                : "尚未保存",
            );
          }
        })
        .catch((error) => {
          if (loadedQuestion.current === key)
            setAnswerStatus("保存失败，请手动重试");
          errorToast(error);
        });
    }, 800);
    return () => window.clearTimeout(timer);
  }, [
    sessionId,
    question,
    ownAnswer,
    busy,
    feedback,
    s?.status,
    persistAnswer,
  ]);
  const currentQuestionId = question?.id;
  useEffect(() => {
    if (!sessionId || !currentQuestionId || s?.status !== "active" || feedback)
      return;
    const questionId = currentQuestionId;
    let pending = false;
    function saveTime() {
      if (pending || loadedQuestion.current !== sessionId + ":" + questionId)
        return;
      pending = true;
      void post("/v3/practice/" + sessionId + "/time", {
        content_id: questionId,
        duration_seconds: Math.min(
          14400,
          baseDuration.current +
            Math.floor((Date.now() - start.current) / 1000),
        ),
      })
        .then(() => {
          if (loadedQuestion.current === sessionId + ":" + questionId)
            setAnswerStatus((status) =>
              status === "计时保存失败，稍后重试" ? "已保存" : status,
            );
        })
        .catch(() => {
          if (
            loadedQuestion.current === sessionId + ":" + questionId &&
            !latestDraft.current.rated &&
            !latestDraft.current.completed
          )
            setAnswerStatus("计时保存失败，稍后重试");
        })
        .finally(() => {
          pending = false;
        });
    }
    function onVisibilityChange() {
      if (document.visibilityState === "hidden") saveTime();
    }
    document.addEventListener("visibilitychange", onVisibilityChange);
    const timer = window.setInterval(() => {
      if (document.visibilityState === "visible") saveTime();
    }, 10000);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", onVisibilityChange);
    };
  }, [sessionId, currentQuestionId, s?.status, feedback]);

  useEffect(() => {
    const guard = (event: BeforeUnloadEvent) => {
      const draft = latestDraft.current;
      if (
        draft.sessionId &&
        draft.questionId &&
        !draft.rated &&
        !draft.completed &&
        draft.ownAnswer !== lastSavedAnswer.current
      ) {
        event.preventDefault();
        event.returnValue = "";
      }
    };
    window.addEventListener("beforeunload", guard);
    return () => {
      window.removeEventListener("beforeunload", guard);
      const draft = latestDraft.current;
      if (
        draft.sessionId &&
        draft.questionId &&
        !draft.rated &&
        !draft.completed &&
        draft.ownAnswer !== lastSavedAnswer.current
      )
        void persistAnswer(draft.sessionId, {
          content_id: draft.questionId,
          answer: draft.ownAnswer,
          duration_seconds: Math.min(
            14400,
            baseDuration.current +
              Math.floor((Date.now() - start.current) / 1000),
          ),
        }).catch(errorToast);
    };
  }, [persistAnswer]);
  useEffect(() => {
    return () => setFocus(false);
  }, [setFocus]);
  useEffect(() => {
    if (sessionId && s?.status === "active") setFocus(true);
  }, [sessionId, s?.mode, s?.status, setFocus]);
  function loadPreset(o: Record<string, any>) {
    setMode(o.mode);
    setLimit(o.limit);
    setProjectId(o.project_id || 0);
    setProjectAnswer(o.project_answer);
    setSelectedCats(o.category_ids);
    setDifficulty(o.difficulty || "");
    setFrequency(String(o.frequency || ""));
    setTags(o.tags.join(","));
    setFilters({
      favorite: o.favorite,
      wrong: o.wrong,
      new_only: o.new_only,
      due_only: o.due_only,
    });
    setOrder(o.order);
    setClock(o.clock);
    setSeconds(o.seconds);
    setResponse(o.response);
    setAll(o.all_questions);
    setQuotas(o.quotas);
    setByCategory(!!Object.keys(o.quotas).length);
  }
  const presetId = Number(search.get("preset"));
  const applied = useRef(0);
  useEffect(() => {
    const preset = presets.data?.find((p) => p.id === presetId);
    if (preset && applied.current !== presetId) {
      loadPreset(preset.options);
      applied.current = presetId;
    }
  }, [presetId, presets.data]);
  const resumed = useRef("");
  useEffect(() => {
    if (!sessionId || s?.status !== "paused" || resumed.current === sessionId)
      return;
    resumed.current = sessionId;
    void patch("/practice/" + sessionId, { status: "active" })
      .then(() => refresh("practice"))
      .catch(errorToast);
  }, [sessionId, s?.status]);
  function options() {
    return {
      order,
      clock,
      seconds,
      response,
      all_questions: all,
      quotas: byCategory
        ? Object.fromEntries(selectedCats.map((id) => [id, quotas[id] ?? 1]))
        : {},
      mode,
      limit,
      project_id: projectId || null,
      project_answer: projectAnswer,
      question_ids: selectedQuestion ? [selectedQuestion] : [],
      category_ids: selectedCats,
      difficulty: difficulty || undefined,
      frequency: frequency ? Number(frequency) : undefined,
      tags: tags
        .split(/[,，]/)
        .map((v) => v.trim())
        .filter(Boolean),
      ...filters,
    };
  }
  async function create() {
    setBusy(true);
    try {
      let data;
      try {
        data = await post("/practice", options());
      } catch (e) {
        if (
          !(e instanceof Error) ||
          !e.message.includes("配额不足") ||
          !confirm(e.message + "。按实际题量开始？")
        )
          throw e;
        data = await post("/practice", {
          ...options(),
          accept_shortfall: true,
        });
      }

      setSearch({ session: String(data.id) });
      loadedQuestion.current = null;
      if (mode === "focus") setFocus(true);
      await refresh();
    } catch (e) {
      errorToast(e);
    } finally {
      setBusy(false);
    }
  }
  async function answer(rating?: number) {
    if (!question || !sessionId || busy) return false;
    setBusy(true);
    try {
      const result = await persistAnswer(sessionId, {
        content_id: question.id,
        answer: ownAnswer,
        ...(rating ? { rating } : {}),
        duration_seconds: elapsed(),
      });
      lastSavedAnswer.current = ownAnswer;
      setAnswerStatus("已保存");
      if (rating) {
        setFeedback({ ...result, rating });
        await refresh();
      }
      return true;
    } catch (e) {
      errorToast(e);
      setAnswerStatus("保存失败，请手动重试");
      return false;
    } finally {
      setBusy(false);
    }
  }
  async function move(delta: number) {
    if (!sessionId || busy) return;
    setBusy(true);
    try {
      if (question && !feedback)
        await persistAnswer(sessionId, {
          content_id: question.id,
          answer: ownAnswer,
          duration_seconds: elapsed(),
        });
      lastSavedAnswer.current = ownAnswer;
      const next = position + delta;
      if (next >= questions.length) {
        await patch(`/practice/${sessionId}`, {
          status: "completed",
        });
        setFocus(false);
      } else
        await patch(`/practice/${sessionId}`, { position: Math.max(0, next) });
      loadedQuestion.current = null;
      await refresh();
    } catch (e) {
      errorToast(e);
    } finally {
      setBusy(false);
    }
  }
  const controls = useRef({ answer, move, revealed, feedback });
  controls.current = { answer, move, revealed, feedback };
  useEffect(() => {
    function key(e: KeyboardEvent) {
      if (!sessionId || !question) return;
      if (
        (e.target as HTMLElement)?.closest(
          "input,textarea,[contenteditable=true],select",
        )
      )
        return;
      if (e.key === " ") {
        e.preventDefault();
        setRevealed((v) => !v);
      }
      if (e.key === "ArrowRight") {
        e.preventDefault();
        void controls.current.move(1);
      }
      if (e.key === "ArrowLeft") {
        e.preventDefault();
        void controls.current.move(-1);
      }
      if (
        /[1-4]/.test(e.key) &&
        e.key.length === 1 &&
        controls.current.revealed &&
        !controls.current.feedback
      ) {
        e.preventDefault();
        void controls.current.answer(Number(e.key));
      }
    }
    document.addEventListener("keydown", key);
    return () => document.removeEventListener("keydown", key);
  }, [sessionId, question]);
  if (sessionId) {
    if (active.isLoading) return <Loading />;
    if (active.isError) return <ErrorState error={active.error} />;
    if (s.status === "completed" || position >= questions.length) {
      const rated = s.answers?.filter((a: any) => a.rating) || [];
      const categoryResults = new Map<
        number | null,
        {
          name: string;
          total: number;
          rated: number;
          difficult: number;
          seconds: number;
        }
      >();
      const answers = new Map<
        number,
        { rating: number | null; duration_seconds: number }
      >(s.answers.map((a: any) => [a.content_id, a]));
      for (const item of questions) {
        const key = item.category_id ?? null;
        const group = categoryResults.get(key) ?? {
          name: item.category_name || "未分类",
          total: 0,
          rated: 0,
          difficult: 0,
          seconds: 0,
        };
        const answer = answers.get(item.id);
        group.total++;
        group.seconds += answer?.duration_seconds || 0;
        if (answer?.rating != null) {
          group.rated++;
          if (answer.rating <= 2) group.difficult++;
        }
        categoryResults.set(key, group);
      }
      const groups = [...categoryResults.values()].sort(
        (a, b) =>
          b.difficult - a.difficult || a.name.localeCompare(b.name, "zh-CN"),
      );
      return (
        <div className="practice-session">
          <PageHead
            title="本轮练习复盘"
            description="这次练习已保存，你可以在学习统计中查看积累。"
          />
          <div className="panel practice-question">
            <div className="dashboard-stats">
              {[
                { title: "本轮题目", value: questions.length },
                { title: "已评价", value: rated.length },
                {
                  title: "基本掌握及以上",
                  value: rated.filter((a: any) => a.rating >= 3).length,
                },
                {
                  title: "需要再练",
                  value: rated.filter((a: any) => a.rating <= 2).length,
                },
              ].map((v) => (
                <div className="stat-card" key={v.title}>
                  <div className="stat-label">{v.title}</div>
                  <div className="stat-number">{v.value}</div>
                </div>
              ))}
            </div>
            <p>
              本轮记录用时{" "}
              {Math.floor(
                s.answers.reduce(
                  (sum: number, a: { duration_seconds: number }) =>
                    sum + a.duration_seconds,
                  0,
                ) / 60,
              )}{" "}
              分钟
            </p>
            {!!s.missing_ids?.length && (
              <p>
                另有 {s.missing_ids.length}{" "}
                道题已不可用，分类复盘仅包含当前可查看的题目。
              </p>
            )}
            <h2>分类复盘</h2>
            <p className="muted">
              按本轮自评统计，需要再练包括「完全忘记」和「回答困难」。
            </p>
            {groups.length ? (
              <div className="practice-category-summary">
                {groups.map((group, index) => (
                  <section key={index}>
                    <h3>{group.name}</h3>
                    <p>
                      {group.total} 题 · 已评价 {group.rated} · 需要再练{" "}
                      {group.difficult} · 未评价 {group.total - group.rated} ·
                      用时 {Math.floor(group.seconds / 60)} 分{" "}
                      {group.seconds % 60} 秒
                    </p>
                  </section>
                ))}
              </div>
            ) : (
              <p>当前没有可查看的题目。</p>
            )}
            <h2>需要再练的题目</h2>
            {questions
              .filter((q) =>
                rated.some(
                  (a: { content_id: number; rating: number }) =>
                    a.content_id === q.id && a.rating <= 2,
                ),
              )
              .map((q) => (
                <p key={q.id}>
                  <Link to={"/workspace/questions/" + q.id}>
                    {q.category_name || "未分类"} · {q.title}
                  </Link>{" "}
                  {q.review_due && dateLabel(q.review_due, true)}
                </p>
              ))}
            <Link to="/workspace/reviews">查看待复习题目</Link>
            <div className="row-actions">
              <Button
                onClick={() => {
                  setSearch({});
                  setFeedback(null);
                }}
              >
                开始新的练习
              </Button>
              <Button asChild variant="secondary">
                <Link to="/workspace/wrong">查看错题本</Link>
              </Button>
            </div>
          </div>
        </div>
      );
    }
    return (
      <div className="practice-session">
        <div className="practice-progress-head">
          <span>
            主动回忆 · 第 {position + 1} / {questions.length} 题
          </span>
          {s.filters?.clock && s.filters.clock !== "none" && (
            <PracticeClock
              mode={s.filters.clock}
              seconds={s.filters.seconds}
              elapsed={() =>
                (feedback ? existing?.duration_seconds || 0 : elapsed()) +
                (s.filters.clock === "single"
                  ? 0
                  : s.answers
                      .filter((a: any) => a.content_id !== question?.id)
                      .reduce((n: number, a: any) => n + a.duration_seconds, 0))
              }
              finish={() => void move(questions.length)}
            />
          )}
          <Button
            variant="ghost"
            size="sm"
            disabled={busy}
            onClick={async () => {
              try {
                if (!(await answer())) return;
                await patch(`/practice/${sessionId}`, { status: "paused" });
                setSearch({});
                setFocus(false);
                await refresh();
              } catch (error) {
                errorToast(error);
              }
            }}
          >
            <Pause size={14} />
            稍后继续
          </Button>
        </div>
        <div className="progress-track">
          <span
            style={{ width: `${((position + 1) / questions.length) * 100}%` }}
          />
        </div>
        <AnimatePresence mode="wait">
          <motion.div
            className="practice-question"
            key={question?.id}
            initial={{ opacity: 0, x: 15 }}
            animate={{ opacity: 1, x: 0 }}
            exit={{ opacity: 0, x: -15 }}
            transition={{ duration: 0.17 }}
          >
            <Badge>{difficultyLabels[question?.difficulty || "easy"]}</Badge>
            {question && (
              <Button
                variant="ghost"
                aria-pressed={!!question.favorite}
                onClick={async () => {
                  try {
                    await patch("/content/" + question.id + "/personal", {
                      favorite: !question.favorite,
                    });
                    await refresh("practice", "content");
                  } catch (e) {
                    errorToast(e);
                  }
                }}
              >
                {question.favorite ? "★ 已收藏" : "☆ 收藏"}
              </Button>
            )}
            <h1>{question?.title}</h1>
            <div className="tag-list">
              {question?.tags?.map((t) => (
                <Badge key={t}>{t}</Badge>
              ))}
            </div>
            <Markdown content={question?.body} />
            <div className="recall-hint">
              试着用自己的话解释。先回忆核心原理，再补充例子与边界条件。
            </div>
            {feedback ? (
              <section className="submitted-answer">
                <h3>本轮回答</h3>
                <Markdown
                  content={
                    ownAnswer || "*这次使用了口头回忆，没有记录文字回答。*"
                  }
                />
                <p className="field-hint">
                  评价已提交。重新作答时可以创建新的练习。
                </p>
              </section>
            ) : s.filters?.response === "oral" ||
              s.filters?.response === "read" ? null : (
              <Field label="我的回答">
                <MarkdownEditor
                  compact
                  value={ownAnswer}
                  onChange={setOwnAnswer}
                  label="我的回答"
                  minHeight="150px"
                  onSave={() => void answer()}
                />
              </Field>
            )}
            {!feedback && (
              <p className="field-hint" role="status">
                {answerStatus} · 回答在停止输入后自动保存
              </p>
            )}
            {question && ownAnswer.trim() && (
              <Button
                busy={savingPersonal}
                variant="secondary"
                onClick={async () => {
                  setSavingPersonal(true);
                  try {
                    await post("/answers/" + question.id + "/personal", {
                      body_md: ownAnswer,
                      label: "练习回答",
                    });
                    await refresh("answer-library");
                    toast("已保存为独立个人答案");
                  } catch (e) {
                    errorToast(e);
                  } finally {
                    setSavingPersonal(false);
                  }
                }}
              >
                保存为我的答案
              </Button>
            )}
            {s.mode === "selftest" && sessionId && question && (
              <InterviewCoach
                key={question.id}
                session={sessionId}
                question={question.id}
                version={question.version}
                answer={ownAnswer}
              />
            )}
            <div className="practice-answer-toggle">
              <Button
                variant={revealed ? "secondary" : "default"}
                onClick={() => setRevealed(!revealed)}
              >
                {revealed ? "隐藏答案" : "显示答案"}
                <span className="muted">Space</span>
              </Button>
            </div>
            <AnimatePresence>
              {revealed && (
                <motion.div
                  className="practice-answer"
                  initial={{ height: 0, opacity: 0 }}
                  animate={{ height: "auto", opacity: 1 }}
                  exit={{ height: 0, opacity: 0 }}
                >
                  <h3>参考答案</h3>
                  {question && (
                    <AnswerLibrary
                      key={question.id}
                      questionId={question.id}
                      practiceId={Number(sessionId)}
                      projectId={s.filters?.project_id}
                    />
                  )}
                  {feedback ? (
                    <div className="recall-hint" role="status">
                      <Check size={16} /> 已记录：{ratings[feedback.rating - 1]}
                      {(feedback.due ||
                        feedback.review?.due ||
                        question.review_due) && (
                        <p>
                          下次复习：
                          {dateLabel(
                            feedback.due ||
                              feedback.review?.due ||
                              question.review_due,
                            true,
                          )}
                        </p>
                      )}
                    </div>
                  ) : (
                    <div className="rating-buttons">
                      {ratings.map((r, i) => (
                        <button
                          className={`rating-${i + 1}`}
                          key={r}
                          disabled={busy}
                          onClick={() => void answer(i + 1)}
                        >
                          {r}
                          <small>快捷键 {i + 1}</small>
                        </button>
                      ))}
                    </div>
                  )}
                </motion.div>
              )}
            </AnimatePresence>
          </motion.div>
        </AnimatePresence>
        <div className="practice-navigation">
          <Button
            variant="secondary"
            disabled={position === 0 || busy}
            onClick={() => void move(-1)}
          >
            上一题
          </Button>
          <Button
            variant="ghost"
            busy={busy}
            disabled={!!feedback}
            onClick={() => void answer()}
          >
            保存回答
          </Button>
          <Button disabled={busy} onClick={() => void move(1)}>
            {position === questions.length - 1 ? "完成本轮练习" : "下一题"}
          </Button>
        </div>
        <p className="practice-shortcuts">
          Space 显示答案 · 1–4 评价 · ← → 切换题目 · 可随时暂停并恢复
        </p>
      </div>
    );
  }
  return (
    <>
      <PageHead title="主动回忆" />
      <div className="practice-setup-grid">
        <section className="panel practice-setup">
          <div className="practice-create-bar">
            <div>
              <h2>创建一次练习</h2>
              <p className="muted">先选练习方式，其他条件可按需调整。</p>
            </div>
            <Button busy={busy} onClick={() => void create()}>
              <Play size={16} />
              创建练习
            </Button>
          </div>
          <Field label="练习方案">
            <select
              value=""
              onChange={(e) => {
                const o = presets.data?.find(
                  (p) => p.id === Number(e.target.value),
                )?.options;
                if (!o) return;
                loadPreset(o);
              }}
            >
              <option value="">载入已存方案</option>
              {presets.data?.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </select>
          </Field>
          <Button
            variant="secondary"
            onClick={async () => {
              const name = prompt("方案名称");
              if (!name) return;
              try {
                await post("/v3/practice/presets", {
                  name,
                  options: { ...options(), question_ids: [] },
                });
                await presets.refetch();
                toast("方案已保存");
              } catch (e) {
                errorToast(e);
              }
            }}
          >
            保存当前方案
          </Button>
          <div className="form-row">
            <Field label="出题顺序">
              <select value={order} onChange={(e) => setOrder(e.target.value)}>
                {Object.entries({
                  default: "按模式",
                  random: "随机",
                  sequential: "顺序",
                  weak: "薄弱优先",
                  due: "到期优先",
                }).map(([k, v]) => (
                  <option key={k} value={k}>
                    {v}
                  </option>
                ))}
              </select>
            </Field>
            <Field label="回答方式">
              <select
                value={response}
                onChange={(e) => setResponse(e.target.value)}
              >
                <option value="write">书面回答</option>
                <option value="oral">口述回忆</option>
                <option value="read">直接阅读</option>
              </select>
            </Field>
          </div>
          <div className="form-row">
            <Field label="计时">
              <select value={clock} onChange={(e) => setClock(e.target.value)}>
                <option value="none">不限时</option>
                <option value="up">正计时</option>
                <option value="total">整轮倒计时</option>
                <option value="single">单题倒计时</option>
              </select>
            </Field>
            {["total", "single"].includes(clock) && (
              <Field label="时限（秒）">
                <input
                  type="number"
                  min="1"
                  max="28800"
                  value={seconds}
                  onChange={(e) => setSeconds(+e.target.value)}
                />
              </Field>
            )}
          </div>
          {selectedQuestion && (
            <p className="recall-hint">
              本轮仅练习你选择的题目 #{selectedQuestion}。
            </p>
          )}
          <div className="mode-grid">
            {modes.map((m) => (
              <button
                key={m.id}
                className={cn("mode-option", mode === m.id && "active")}
                onClick={() => setMode(m.id)}
              >
                <strong>{m.name}</strong>
                <small>{m.desc}</small>
              </button>
            ))}
          </div>
          <Field label="专项项目">
            <select
              value={projectId}
              onChange={(e) => setProjectId(+e.target.value)}
            >
              <option value={0}>全部项目与知识点</option>
              {projects.data?.items?.map((p) => (
                <option value={p.id} key={p.id}>
                  {p.title}
                </option>
              ))}
            </select>
          </Field>
          {!!projectId && (
            <Field label="项目答案筛选">
              <select
                value={projectAnswer}
                onChange={(e) => setProjectAnswer(e.target.value)}
              >
                <option value="any">所有已确认关联</option>
                <option value="approved">已有确认答案</option>
                <option value="missing">缺少项目答案</option>
                <option value="weak">薄弱知识点</option>
              </select>
            </Field>
          )}
          <fieldset className="field" aria-describedby="practice-category-hint">
            <legend className="field-label">知识范围</legend>
            <label>
              <input
                type="checkbox"
                checked={byCategory}
                onChange={(e) => setByCategory(e.target.checked)}
              />
              按分类分配题量
            </label>
            {!byCategory && (
              <label>
                <input
                  type="checkbox"
                  checked={all}
                  onChange={(e) => setAll(e.target.checked)}
                />
                全部符合条件的题目
              </label>
            )}
            <input
              type="search"
              aria-label="搜索知识分类"
              placeholder="搜索分类名称"
              value={categorySearch}
              onChange={(e) => setCategorySearch(e.target.value)}
            />
            <p className="muted" aria-live="polite">
              {selectedCats.length
                ? `已选 ${selectedCats.length} 个分类`
                : "当前范围：全部题库"}
              {selectedCats.length > 0 && (
                <Button
                  size="sm"
                  variant="ghost"
                  onClick={() => setSelectedCats([])}
                >
                  清空分类
                </Button>
              )}
            </p>
            <div className="category-checks practice-category-options">
              {cats.data?.items
                .filter((c) =>
                  c.name
                    .toLocaleLowerCase()
                    .includes(categorySearch.trim().toLocaleLowerCase()),
                )
                .filter(
                  (c, i) =>
                    showAllCategories ||
                    !!categorySearch.trim() ||
                    i < 8 ||
                    selectedCats.includes(c.id),
                )
                .map((c) => (
                  <label key={c.id}>
                    <input
                      type="checkbox"
                      checked={selectedCats.includes(c.id)}
                      onChange={(e) =>
                        setSelectedCats((v) =>
                          e.target.checked
                            ? [...v, c.id]
                            : v.filter((i) => i !== c.id),
                        )
                      }
                    />
                    {c.name}
                  </label>
                ))}
            </div>
            {!categorySearch.trim() && (cats.data?.items.length || 0) > 8 && (
              <Button
                size="sm"
                variant="secondary"
                aria-expanded={showAllCategories}
                onClick={() => setShowAllCategories((value) => !value)}
              >
                {showAllCategories
                  ? "收起分类"
                  : `浏览全部 ${cats.data?.items.length} 个分类`}
              </Button>
            )}
            {categorySearch.trim() &&
              !cats.data?.items.some((c) =>
                c.name
                  .toLocaleLowerCase()
                  .includes(categorySearch.trim().toLocaleLowerCase()),
              ) && <p className="muted">没有匹配的分类，已选范围保持不变。</p>}
            {byCategory &&
              selectedCats.map((id) => (
                <Field
                  key={id}
                  label={
                    (cats.data?.items.find((c) => c.id === id)?.name || id) +
                    " 题量"
                  }
                >
                  <input
                    type="number"
                    min="1"
                    max="200"
                    value={quotas[id] ?? 1}
                    onChange={(e) =>
                      setQuotas({ ...quotas, [id]: +e.target.value })
                    }
                  />
                </Field>
              ))}
            <small id="practice-category-hint">
              未选择分类时，使用全部题库。
            </small>
          </fieldset>
          <div className="form-row">
            <Field label="练习题量">
              <input
                type="number"
                min="1"
                max="200"
                disabled={all || byCategory}
                value={limit}
                onChange={(e) => setLimit(Number(e.target.value))}
              />
            </Field>
            <Field label="难度">
              <select
                value={difficulty}
                onChange={(e) => setDifficulty(e.target.value)}
              >
                <option value="">所有难度</option>
                {Object.entries(difficultyLabels).map(([k, v]) => (
                  <option key={k} value={k}>
                    {v}
                  </option>
                ))}
              </select>
            </Field>
            <Field label="面试频率">
              <select
                value={frequency}
                onChange={(e) => setFrequency(e.target.value)}
              >
                <option value="">全部</option>
                {[1, 2, 3, 4, 5].map((i) => (
                  <option key={i} value={i}>
                    {i} 星
                  </option>
                ))}
              </select>
            </Field>
          </div>
          <Field label="标签筛选">
            <input
              value={tags}
              onChange={(e) => setTags(e.target.value)}
              placeholder="逗号分隔，可留空"
            />
          </Field>
          <div className="category-checks">
            {[
              ["favorite", "只练收藏"],
              ["wrong", "只练错题"],
              ["new_only", "尚未学习"],
              ["due_only", "到期复习"],
            ].map(([k, l]) => (
              <label key={k}>
                <input
                  type="checkbox"
                  checked={!!filters[k]}
                  onChange={(e) =>
                    setFilters((s) => ({ ...s, [k]: e.target.checked }))
                  }
                />
                {l}
              </label>
            ))}
          </div>
          <p className="muted practice-setup-summary">
            {selectedCats.length
              ? `已选择 ${selectedCats.length} 个分类`
              : "使用全部题库"}{" "}
            ·{" "}
            {all
              ? "全部符合条件的题目"
              : byCategory
                ? "按分类分配题量"
                : `${limit} 道题`}
            。创建后可暂停并继续。
          </p>
        </section>
        <section className="panel">
          <div className="panel-head">
            <h2>继续上次的思考</h2>
            <History size={18} />
          </div>
          <div className="session-list">
            {sessions.isLoading ? (
              <Loading />
            ) : sessions.data?.items?.length ? (
              sessions.data.items.slice(0, 15).map((s: any) => (
                <div className="session-row" key={s.id}>
                  <Layers size={20} />
                  <div>
                    <strong>
                      {modes.find((m) => m.id === s.mode)?.name || "学习会话"}
                    </strong>
                    <small>
                      {dateLabel(s.started_at || s.created_at, true)} ·{" "}
                      {s.position || 0} /{" "}
                      {s.question_ids?.length || s.total || 0}
                    </small>
                  </div>
                  <Button
                    variant="secondary"
                    size="sm"
                    onClick={async () => {
                      if (s.status === "paused")
                        await patch(`/practice/${s.id}`, { status: "active" });
                      setSearch({ session: String(s.id) });
                      loadedQuestion.current = null;
                    }}
                  >
                    {s.status === "completed" ? "查看复盘" : "恢复练习"}
                  </Button>
                </div>
              ))
            ) : (
              <Empty
                title="还没有练习记录"
                description="每次练习都会保存进度与回答。"
              />
            )}
          </div>
        </section>
      </div>
    </>
  );
}
type ReviewIntent = { rating: number; answer: string; request_id: string };
const reviewIntentKey = (contentId: number) => `review-intent:${contentId}`;

export function ReviewsPage() {
  const [scope, setScope] = useState("due"),
    [active, setActive] = useState<Content | null>(null),
    [shown, setShown] = useState(false),
    [historyId, setHistoryId] = useState<number | null>(null),
    [schedule, setSchedule] = useState<Content | null>(null),
    [due, setDue] = useState(""),
    [busy, setBusy] = useState(false),
    [answer, setAnswer] = useState("");
  const pending = active
    ? readDraft<ReviewIntent>(reviewIntentKey(active.id))
    : null;
  const query = useQuery<PageResult<Content>>({
    queryKey: ["reviews", scope],
    queryFn: () => api(`/reviews?scope=${scope}&page_size=100`),
  });
  const history = useQuery({
    queryKey: ["review-history", historyId],
    queryFn: () => api(`/reviews/${historyId}/history`),
    enabled: !!historyId,
  });
  async function rate(rating: number) {
    if (!active || busy) return;
    setBusy(true);
    const key = reviewIntentKey(active.id);
    try {
      const payload = readDraft<ReviewIntent>(key) || {
        rating,
        answer,
        request_id: crypto.randomUUID(),
      };
      writeDraft(key, payload);
      const r = await post(`/reviews/${active.id}`, payload);
      clearDraft(key);
      toast(`已保存，下次复习 ${dateLabel(r.due, true)}`);
      setActive(null);
      setShown(false);
      setAnswer("");
      await refresh();
    } catch (e) {
      if (e instanceof ApiError && [400, 403, 404, 409, 422].includes(e.status))
        clearDraft(key);
      errorToast(e);
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      <PageHead
        title="间隔复习"
        description="Py-FSRS 根据真实反馈安排复习，掌握程度与调度状态分别记录。"
        actions={
          <>
            <Button
              onClick={async () => {
                try {
                  const session = await post("/practice", {
                    due_only: true,
                    order: "due",
                    response: "oral",
                    limit: 50,
                  });
                  window.location.assign(
                    "/workspace/practice?session=" + session.id,
                  );
                } catch (e) {
                  errorToast(e);
                }
              }}
            >
              连续复习到期题目
            </Button>
            <Button asChild variant="secondary">
              <Link to="/workspace/settings?tab=review">复习设置</Link>
            </Button>
          </>
        }
      />
      <Tabs
        group="reviews"
        value={scope}
        onChange={setScope}
        items={[
          { value: "due", label: "今日待复习" },
          { value: "overdue", label: "已逾期" },
          { value: "new", label: "新题" },
          { value: "difficult", label: "易忘题" },
          { value: "all", label: "全部卡片" },
        ]}
      />
      <div {...tabPanel("reviews", scope)}>
        {query.isLoading ? (
          <Loading />
        ) : query.isError ? (
          <ErrorState error={query.error} />
        ) : !query.data?.items.length ? (
          <Empty
            title="这个队列已经清空"
            description="可以学习新题，或去记录新的知识。"
            action={
              <Button variant="secondary" onClick={() => setScope("new")}>
                看看新题
              </Button>
            }
          />
        ) : (
          <div className="review-list">
            {query.data.items.map((c) => (
              <div className="review-row" key={c.id}>
                <div>
                  <Badge>{difficultyLabels[c.difficulty || "easy"]}</Badge>
                  <h3>{c.title}</h3>
                  <small>
                    {c.review_due
                      ? `计划复习 ${dateLabel(c.review_due, true)}`
                      : "尚未开始复习"}
                    {c.review_suspended ? " · 已暂停" : ""}
                  </small>
                </div>
                <div className="review-controls">
                  <IconButton
                    label="查看复习历史"
                    onClick={() => setHistoryId(c.id)}
                  >
                    <History size={16} />
                  </IconButton>
                  <IconButton
                    label="调整复习日期"
                    onClick={() => {
                      setSchedule(c);
                      setDue(c.review_due ? zonedInput(c.review_due) : "");
                    }}
                  >
                    <CalendarDays size={16} />
                  </IconButton>
                  <Button
                    variant="ghost"
                    size="sm"
                    onClick={async () => {
                      try {
                        await patch(`/reviews/${c.id}`, {
                          suspended: !c.review_suspended,
                        });
                        await refresh();
                      } catch (e) {
                        errorToast(e);
                      }
                    }}
                  >
                    {c.review_suspended ? "恢复" : "暂停"}
                  </Button>
                  <Button
                    size="sm"
                    onClick={() => {
                      setActive(c);
                      const intent = readDraft<ReviewIntent>(
                        reviewIntentKey(c.id),
                      );
                      setShown(!!intent);
                      setAnswer(intent?.answer || "");
                    }}
                  >
                    开始复习
                  </Button>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
      <Modal
        open={!!active}
        onOpenChange={(v) => !v && !busy && setActive(null)}
        title={active?.title || "复习"}
        wide
      >
        <Markdown content={active?.body} />
        <Field label="我的回答">
          <textarea
            rows={4}
            readOnly={busy || !!pending}
            maxLength={500000}
            value={answer}
            onChange={(e) => setAnswer(e.target.value)}
          />
        </Field>
        <Button variant="secondary" onClick={() => setShown(!shown)}>
          {shown ? "隐藏答案" : "显示答案"}
        </Button>
        <AnimatePresence>
          {shown && (
            <motion.div
              initial={{ height: 0, opacity: 0 }}
              animate={{ height: "auto", opacity: 1 }}
              exit={{ height: 0, opacity: 0 }}
              className="practice-answer"
            >
              {active?.kind === "question" ? (
                <AnswerLibrary key={active.id} questionId={active.id} />
              ) : (
                active && (
                  <Markdown
                    content={
                      [
                        active.answer,
                        active.explanation,
                        ...(active.extra?.solutions || []).map(
                          (solution: {
                            title?: string;
                            approach?: string;
                            language?: string;
                            code?: string;
                          }) =>
                            [
                              solution.title && "### " + solution.title,
                              solution.approach,
                              solution.code &&
                                "\n```" +
                                  (solution.language || "") +
                                  "\n" +
                                  solution.code +
                                  "\n```",
                            ]
                              .filter(Boolean)
                              .join("\n\n"),
                        ),
                      ]
                        .filter(Boolean)
                        .join("\n\n") || "*尚未记录解法。*"
                    }
                  />
                )
              )}
              {pending && !busy && (
                <p role="status">
                  上次提交的结果尚未确认。再次提交同一评分即可核对。
                </p>
              )}
              <div className="rating-buttons">
                {ratings.map((r, i) => (
                  <button
                    key={r}
                    disabled={busy || (!!pending && pending.rating !== i + 1)}
                    onClick={() => void rate(i + 1)}
                  >
                    {r}
                    <small>更新下次复习时间</small>
                  </button>
                ))}
              </div>
            </motion.div>
          )}
        </AnimatePresence>
      </Modal>
      <Modal
        open={!!historyId}
        onOpenChange={(v) => !v && setHistoryId(null)}
        title="复习历史"
      >
        {history.isLoading ? (
          <Loading />
        ) : history.data?.items?.length ? (
          history.data.items.map((r: any) => (
            <div className="revision-row" key={r.id}>
              <div>
                <strong>{ratings[r.rating - 1]}</strong>
                <small>{dateLabel(r.reviewed_at || r.created_at, true)}</small>
                <p>下次复习 {dateLabel(r.due || r.next_due, true)}</p>
              </div>
            </div>
          ))
        ) : (
          <Empty title="还没有复习记录" />
        )}
      </Modal>
      <Modal
        open={!!schedule}
        onOpenChange={(v) => !v && setSchedule(null)}
        title="调整复习计划"
      >
        <Field label="下一次复习时间">
          <input
            type="datetime-local"
            value={due}
            onChange={(e) => setDue(e.target.value)}
          />
        </Field>
        <Button
          onClick={async () => {
            try {
              await patch(`/reviews/${schedule!.id}`, { due: zonedToISO(due) });
              setSchedule(null);
              await refresh();
              toast("复习日期已更新");
            } catch (e) {
              errorToast(e);
            }
          }}
        >
          保存复习日期
        </Button>
        <details className="form-hint" style={{ marginTop: 25 }}>
          <summary>重置这道题的调度状态</summary>
          <p>清空当前 FSRS 卡片状态，历史日志保留。</p>
          <Button
            variant="danger"
            size="sm"
            onClick={async () => {
              if (!window.confirm("确认重置这道题的复习状态？")) return;
              try {
                await patch(`/reviews/${schedule!.id}`, {
                  reset: true,
                  confirm: true,
                });
                setSchedule(null);
                await refresh();
                toast("复习状态已重置");
              } catch (e) {
                errorToast(e);
              }
            }}
          >
            确认重置
          </Button>
        </details>
      </Modal>
    </>
  );
}

function PracticeClock({
  mode,
  seconds,
  elapsed,
  finish,
}: {
  mode: string;
  seconds: number;
  elapsed: () => number;
  finish: () => void;
}) {
  const [, tick] = useState(0);
  useEffect(() => {
    const t = setInterval(() => tick((v) => v + 1), 1000);
    return () => clearInterval(t);
  }, []);
  const n = mode === "up" ? elapsed() : seconds - elapsed(),
    time = Math.abs(n);
  return (
    <span>
      {n <= 0 && mode !== "up" && (
        <>
          时间到，仍可继续 <Button onClick={finish}>结束本轮</Button>
        </>
      )}
      {n < 0 ? "超时 " : ""}
      {Math.floor(time / 60)}:{String(time % 60).padStart(2, "0")}
    </span>
  );
}
