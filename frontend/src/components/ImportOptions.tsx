import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api, post } from "../lib/api";
import { Button, Field, Modal } from "./ui";

interface DocumentAction {
  jid: number;
  documentVersion: string;
  run: (work: () => Promise<void>) => Promise<void>;
}

export function ExtractionControls({
  jid,
  documentVersion,
  pageCount,
  revision,
  disabled,
  dirty,
  run,
  onTrack,
}: DocumentAction & {
  pageCount: number;
  revision: number;
  disabled: boolean;
  dirty: boolean;
  onTrack: (jobId: number) => void;
}) {
  const path = `/v2/import/${jid}`;
  const qc = useQueryClient();
  const [automatic, setAutomatic] = useState(true),
    [generate, setGenerate] = useState(false),
    [budget, setBudget] = useState(500000);
  const [analyzeAgain, setAnalyzeAgain] = useState(false);
  const [extractionOpen, setExtractionOpen] = useState(false);
  const [mode, setMode] = useState("standard"),
    [start, setStart] = useState(1),
    [end, setEnd] = useState(pageCount),
    [model, setModel] = useState("");
  const config = useQuery<{
    models: { id: string; model_id: string; provider_id: string }[];
    roles: Record<string, string>;
  }>({ queryKey: ["ai-config-import"], queryFn: () => api("/ai/config") });
  const auto = automatic && !revision && start === 1 && end === pageCount;
  const analyze = () =>
    run(async () => {
      setAnalyzeAgain(false);
      if (start < 1 || end < start || end > pageCount)
        throw new Error("请选择有效的页码范围");
      const r = await post(path + "/analyze", {
        mode,
        model_id: model || null,
        first_page: start,
        last_page: end,
        expected_revision: revision,
        automatic: auto,
        generate_missing: auto && generate,
        answer_model: auto && generate ? config.data?.roles.answer : null,
        token_limit: auto ? budget : null,
      });
      onTrack(r.job_id);
    });
  return (
    <>
      <button
        className="sr-setup-toggle"
        aria-expanded={!revision || extractionOpen}
        onClick={() => setExtractionOpen(!extractionOpen)}
        disabled={!revision}
      >
        {revision ? "提取设置" : "从原文提取题目"}{" "}
        {revision > 0 && <span>{extractionOpen ? "收起" : "展开"}</span>}
      </button>
      {(!revision || extractionOpen) && (
        <>
          {" "}
          <div className="sr-controls">
            <Field label="提取策略">
              <select value={mode} onChange={(e) => setMode(e.target.value)}>
                <option value="fast">快速</option>
                <option value="standard">标准</option>
                <option value="precise">短分块 · 含坐标</option>
              </select>
            </Field>
            <Field label="提取模型">
              <select value={model} onChange={(e) => setModel(e.target.value)}>
                <option value="">
                  {config.data?.roles.text
                    ? `文本角色 · ${config.data.roles.text}`
                    : "尚未配置"}
                </option>
                {config.data?.models.map((m) => (
                  <option key={m.id} value={m.id}>
                    {m.model_id} · {m.id}
                  </option>
                ))}
              </select>
            </Field>
            <Field label="起始页">
              <input
                type="number"
                min="1"
                max={pageCount}
                value={start}
                onChange={(e) => setStart(+e.target.value)}
              />
            </Field>
            <Field label="结束页">
              <input
                type="number"
                min={start}
                max={pageCount}
                value={end}
                onChange={(e) => setEnd(+e.target.value)}
              />
            </Field>
            {!revision && start === 1 && end === pageCount && (
              <label>
                <input
                  type="checkbox"
                  checked={automatic}
                  onChange={(e) => setAutomatic(e.target.checked)}
                />
                自动归类并私有入库，异常留待校对
              </label>
            )}
            {auto && (
              <>
                <Field label="拆题令牌上限">
                  <input
                    type="number"
                    min={1000}
                    max={20000000}
                    value={budget}
                    onChange={(e) => setBudget(Number(e.target.value))}
                  />
                </Field>
                <label>
                  <input
                    type="checkbox"
                    checked={generate}
                    onChange={(e) => setGenerate(e.target.checked)}
                  />
                  生成缺失答案（单独计费，
                  {config.data?.roles.answer || "未绑定答案模型"}）
                </label>
                <p>
                  提交即授权将本文件的文本、分类和标签发送至{" "}
                  {config.data?.models.find(
                    (m) => m.id === (model || config.data?.roles.text),
                  )?.provider_id || "所选服务"}
                  。系统可新建分类和标签。
                  {generate &&
                    "缺失答案的题干将发送给答案模型，每题独立计算预算。"}
                </p>
              </>
            )}
            <Button
              disabled={
                disabled ||
                dirty ||
                !config.data?.models.length ||
                (auto && generate && !config.data?.roles.answer)
              }
              onClick={() =>
                revision ? setAnalyzeAgain(true) : void analyze()
              }
            >
              {auto ? "授权拆题并自动入库" : "提交智能拆题"}
            </Button>
            {!revision && (
              <Button
                variant="secondary"
                disabled={disabled}
                onClick={() =>
                  void run(async () => {
                    await post(path + "/review", {
                      document_version: documentVersion,
                    });
                    await qc.invalidateQueries({
                      queryKey: ["import-review", jid],
                    });
                  })
                }
              >
                手动分配原文
              </Button>
            )}
          </div>
          {!config.data?.models.length && (
            <p className="muted">
              可在「设置与管理」配置文本模型，或手动分配原文。
            </p>
          )}
        </>
      )}
      <Modal
        open={analyzeAgain}
        onOpenChange={setAnalyzeAgain}
        title="重新拆题"
      >
        <p>
          将重新分析第 {start} 至 {end} 页，此范围的待复核草稿将重新生成。
        </p>
        <Button onClick={() => void analyze()}>重新提交拆题</Button>
      </Modal>
    </>
  );
}

export function ImportAsContent({
  jid,
  filename,
  documentVersion,
  run,
  pending,
}: DocumentAction & { filename: string; pending: boolean }) {
  const path = `/v2/import/${jid}`;
  const [kind, setKind] = useState("note"),
    [title, setTitle] = useState(filename),
    [created, setCreated] = useState(0);
  return (
    <details className="sr-alternative">
      <summary>导入为内容草稿</summary>
      <div className="sr-controls">
        <Field label="内容类型">
          <select value={kind} onChange={(e) => setKind(e.target.value)}>
            {Object.entries({
              article: "博客",
              note: "技术笔记",
              algorithm: "算法笔记",
              interview: "面试总结",
            }).map(([v, n]) => (
              <option key={v} value={v}>
                {n}
              </option>
            ))}
          </select>
        </Field>
        <Field label="内容标题">
          <input
            maxLength={500}
            value={title}
            onChange={(e) => setTitle(e.target.value)}
          />
        </Field>
        <Button
          disabled={!title.trim() || pending}
          onClick={() =>
            void run(async () => {
              const r = await post(path + "/content", {
                kind,
                title: title.trim(),
                document_version: documentVersion,
              });
              setCreated(r.id);
            })
          }
        >
          创建私有草稿
        </Button>
        {created > 0 && (
          <Link to={`/workspace/editor/${created}`}>打开内容草稿</Link>
        )}
      </div>
    </details>
  );
}
