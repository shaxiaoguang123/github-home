import { useQuery } from "@tanstack/react-query";
import { api } from "../lib/api";
import type { Content } from "../lib/types";
import { Markdown } from "./markdown/Renderer";
import { QuestionSources } from "./QuestionSources";
import { ErrorState, Loading, Modal } from "./ui";

type Candidate = {
  title: string;
  stem: string;
  answer: string;
  pages: number[];
};
type SourceAnswer = {
  answer_type: string;
  preferred: boolean;
  status: string;
  current: { body_md: string };
};

export function QuestionComparison({
  questionId,
  candidate,
  onClose,
}: {
  questionId: number | null;
  candidate: Candidate;
  onClose: () => void;
}) {
  const question = useQuery({
    queryKey: ["question", String(questionId)],
    queryFn: () => api<Content>("/content/" + questionId),
    enabled: questionId !== null,
    refetchOnMount: "always",
  });
  const answers = useQuery({
    queryKey: ["answer-library", questionId],
    queryFn: () => api<{ entries: SourceAnswer[] }>("/answers/" + questionId),
    enabled: questionId !== null,
  });
  const available = answers.data?.entries.filter(
    (entry) => entry.answer_type === "source" && entry.status !== "archived",
  );
  const answer = available?.find((entry) => entry.preferred) ?? available?.[0];
  return (
    <Modal
      wide
      open={questionId !== null}
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
      title="对照题目"
      description="核对题干条件、来源答案和原文，再选择入库方式。"
    >
      <div className="sr-comparison">
        <section aria-label="导入候选题">
          <h3>导入候选题</h3>
          <small>来源第 {candidate.pages.join("、")} 页</small>
          <p>
            <strong>{candidate.title}</strong>
          </p>
          {candidate.stem && <Markdown content={candidate.stem} />}
          <h4>来源答案</h4>
          {candidate.answer ? (
            <Markdown content={candidate.answer} />
          ) : (
            <p className="muted">原文暂无答案</p>
          )}
        </section>
        <section aria-label="题库已有题">
          <h3>题库已有题</h3>
          {question.isError ? (
            <ErrorState
              error={question.error}
              retry={() => void question.refetch()}
            />
          ) : !question.data ? (
            <Loading />
          ) : question.data.kind !== "question" ? (
            <p>该内容已不在题库。</p>
          ) : (
            <>
              <small>题目 #{question.data.id}</small>
              <p>
                <strong>{question.data.title}</strong>
              </p>
              {question.data.body && <Markdown content={question.data.body} />}
              <h4>来源答案</h4>
              {answers.isError ? (
                <ErrorState
                  error={answers.error}
                  retry={() => void answers.refetch()}
                />
              ) : !answers.data ? (
                <Loading />
              ) : answer ? (
                <Markdown content={answer.current.body_md} />
              ) : (
                <p className="muted">暂无来源答案</p>
              )}
              {questionId !== null && (
                <QuestionSources key={questionId} questionId={questionId} />
              )}
            </>
          )}
        </section>
      </div>
    </Modal>
  );
}
