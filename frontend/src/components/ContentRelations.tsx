import { useRef, useState } from "react";
import { Link } from "react-router-dom";
import { useQueries } from "@tanstack/react-query";
import { Check, Link2, RotateCcw, SquareCheck } from "lucide-react";
import { api, patch, refresh } from "../lib/api";
import { kindLabels, type Content } from "../lib/types";
import { errorToast, toast } from "../lib/store";
import { Button, Badge } from "./ui";
function ids(...sources: unknown[]): number[] {
  return [
    ...new Set(
      sources
        .flatMap((source) => (Array.isArray(source) ? source : []))
        .filter((value) => Number.isSafeInteger(value) && value > 0),
    ),
  ];
}
export function ContentRelations({
  extra,
  allowReview = false,
}: {
  extra: Record<string, unknown>;
  allowReview?: boolean;
}) {
  const contentIds = ids(
    extra.related_ids,
    extra.related_content_ids,
    extra.related_question_ids,
    extra.related_note_ids,
  );
  const taskIds = ids(extra.related_task_ids);
  const contents = useQueries({
    queries: contentIds.map((id) => ({
      queryKey: ["related-content", id],
      queryFn: () => api<Content>(`/content/${id}`),
      retry: false,
    })),
  });
  const tasks = useQueries({
    queries: taskIds.map((id) => ({
      queryKey: ["task-detail", id],
      queryFn: () => api(`/tasks/${id}`),
      retry: false,
    })),
  });
  const [busy, setBusy] = useState<number[]>([]),
    [added, setAdded] = useState<number[]>([]);
  const pending = useRef(new Set<number>());
  async function schedule(id: number) {
    if (pending.current.has(id)) return;
    pending.current.add(id);
    setBusy((current) => [...current, id]);
    try {
      await patch(`/reviews/${id}`, {
        suspended: false,
        due: new Date().toISOString(),
      });
      setAdded((current) => [...current, id]);
      await refresh();
      toast("已加入今日复习，原有复习历史保留");
    } catch (error) {
      errorToast(error);
    } finally {
      pending.current.delete(id);
      setBusy((current) => current.filter((value) => value !== id));
    }
  }
  if (!contentIds.length && !taskIds.length) return null;
  return (
    <section className="content-relations" aria-label="关联知识与任务">
      <h3>
        <Link2 size={16} />
        关联知识与任务
      </h3>
      {contentIds.map((id, index) => {
        const query = contents[index],
          item = query.data,
          missing = query.isError || !!item?.deleted_at;
        return (
          <div className="content-relation-row" key={`content-${id}`}>
            <div>
              {missing ? (
                <span className="muted">
                  {item?.deleted_at
                    ? `${item.title} · 已在回收站`
                    : `知识 #${id} 已删除或无法访问`}
                </span>
              ) : item ? (
                <Link to={`/workspace/editor/${id}`}>{item.title}</Link>
              ) : (
                <span className="muted">正在读取知识 #{id}…</span>
              )}
              {item && !missing && (
                <small>
                  {kindLabels[item.kind]} · #{id}
                </small>
              )}
            </div>
            {allowReview &&
              item &&
              !missing &&
              ["question", "algorithm"].includes(item.kind) &&
              (added.includes(id) ? (
                <Badge tone="green">
                  <Check size={12} />
                  已加入今日复习
                </Badge>
              ) : (
                <Button
                  size="sm"
                  variant="secondary"
                  busy={busy.includes(id)}
                  aria-label={`加入复习 ${item.title}`}
                  onClick={() => void schedule(id)}
                >
                  <RotateCcw size={13} />
                  加入复习
                </Button>
              ))}
          </div>
        );
      })}
      {taskIds.map((id, index) => {
        const query = tasks[index],
          task = query.data;
        return (
          <div className="content-relation-row" key={`task-${id}`}>
            <div>
              {query.isError ? (
                <span className="muted">任务 #{id} 已删除或无法访问</span>
              ) : (
                <Link to={`/workspace/tasks?task=${id}`}>
                  <SquareCheck size={14} />
                  {task?.title || `正在读取任务 #${id}…`}
                </Link>
              )}
              <small>学习任务 · #{id}</small>
            </div>
            {task && (
              <Badge tone={task.status === "done" ? "green" : "neutral"}>
                {task.status === "done"
                  ? "已完成"
                  : task.status === "doing"
                    ? "进行中"
                    : "待开始"}
              </Badge>
            )}
          </div>
        );
      })}
      {allowReview && added.length > 0 && (
        <Link to="/workspace/reviews" className="text-link">
          前往今日待复习
        </Link>
      )}
    </section>
  );
}
