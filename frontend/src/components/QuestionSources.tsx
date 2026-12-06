import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api } from "../lib/api";
import { Button, ErrorState, Loading } from "./ui";
import "./QuestionSources.css";

interface Source {
  document_id: number;
  document_version: string;
  filename: string;
  pages: number[];
  citations?: { block_ids: string[]; marker: string; text: string }[];
  question_block_ids: string[];
  answer_block_ids: string[];
}

export function QuestionSources({ questionId }: { questionId: number }) {
  const [open, setOpen] = useState(false);
  const [offset, setOffset] = useState(0);
  const sources = useQuery({
    queryKey: ["question-document-sources", questionId, offset],
    queryFn: () =>
      api<{ items: Source[]; total: number }>(
        `/answers/${questionId}/document-sources?offset=${offset}&limit=20`,
      ),
    enabled: open,
  });
  return (
    <details
      className="question-sources"
      open={open}
      onToggle={(e) => setOpen(e.currentTarget.open)}
    >
      <summary>题目来源</summary>
      {open &&
        (sources.isError ? (
          <ErrorState
            error={sources.error}
            retry={() => void sources.refetch()}
          />
        ) : !sources.data ? (
          <Loading />
        ) : (
          <>
            {!sources.data.total && (
              <p className="muted">暂无可定位的原文记录。</p>
            )}
            {sources.data.items.map((s, i) => {
              const path = `/workspace/import/${s.document_id}?version=${encodeURIComponent(s.document_version)}&question=${questionId}`;
              return (
                <div
                  className="question-source-entry"
                  key={s.document_id + ":" + i}
                >
                  <strong>{s.filename}</strong>
                  <small>第 {s.pages.join("、")} 页</small>
                  {s.citations?.map((note) => (
                    <p key={note.block_ids[0]}>
                      <Link
                        to={
                          path +
                          "&block=" +
                          encodeURIComponent(note.block_ids[0])
                        }
                      >
                        文献 {note.marker} · 定位原文
                      </Link>{" "}
                      {note.text}
                    </p>
                  ))}
                  <div className="answer-actions">
                    {s.question_block_ids.map((id, n) => (
                      <Link
                        key={id}
                        to={path + "&block=" + encodeURIComponent(id)}
                      >
                        题干{s.question_block_ids.length > 1 ? n + 1 : "原文"}
                      </Link>
                    ))}
                    {s.answer_block_ids.length > 0 && (
                      <Link
                        to={
                          path +
                          "&block=" +
                          encodeURIComponent(s.answer_block_ids[0])
                        }
                      >
                        答案原文
                      </Link>
                    )}
                  </div>
                </div>
              );
            })}
            {sources.data.total > 20 && (
              <div className="answer-actions">
                <Button
                  variant="ghost"
                  disabled={!offset}
                  onClick={() => setOffset(offset - 20)}
                >
                  上一页来源
                </Button>
                <span>
                  {offset / 20 + 1} / {Math.ceil(sources.data.total / 20)}
                </span>
                <Button
                  variant="ghost"
                  disabled={offset + 20 >= sources.data.total}
                  onClick={() => setOffset(offset + 20)}
                >
                  下一页来源
                </Button>
              </div>
            )}
          </>
        ))}
    </details>
  );
}
