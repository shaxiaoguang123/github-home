import type { Content } from "../lib/types";
import { Badge } from "./ui";
import { Markdown } from "./markdown/Deferred";
import { AnswerLibrary } from "./AnswerLibrary";
import { ContentRelations } from "./ContentRelations";
import { KnowledgeLinks } from "./KnowledgeLinks";

/** Private question reading contract shared by the side panel and full page.
 * Publication uses ContentReading and its separate public response allowlist.
 */
export function QuestionReader({
  item,
  titleAs = "h2",
}: {
  item: Content;
  titleAs?: "h1" | "h2";
}) {
  const Heading = titleAs;
  return (
    <div className="question-reader">
      <Heading className="question-reader-title">{item.title}</Heading>
      {!!item.tags?.length && (
        <div className="tag-list" aria-label="题目标签">
          {item.tags.map((tag) => (
            <Badge key={tag}>{tag}</Badge>
          ))}
        </div>
      )}
      <section className="question-reader-stem" aria-label="题干">
        <Markdown content={item.body} />
      </section>
      <AnswerLibrary
        key={"answers-" + item.id}
        questionId={item.id}
        reviewSources
      />
      {(
        [
          ["personal_notes", "我的笔记"],
          ["oral_answer", "原口述版"],
          ["followups", "原追问"],
          ["explanation", "原理"],
          ["code", "代码"],
          ["pitfalls", "易错点"],
        ] as const
      ).map(([key, label]) => {
        const value = item[key];
        return value ? (
          <details className="question-reader-section" key={key}>
            <summary>{label}</summary>
            <Markdown content={value} />
          </details>
        ) : null;
      })}
      <ContentRelations extra={item.extra || {}} />
      <KnowledgeLinks key={"knowledge-" + item.id} contentId={item.id} />
    </div>
  );
}
