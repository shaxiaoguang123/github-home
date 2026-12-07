import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { operationId } from "../lib/intake";
import { Link, useNavigate } from "react-router-dom";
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
  const navigate = useNavigate();
  const [operation] = useState(operationId);
  const [separate, setSeparate] = useState(true);
  const path = `/v2/import/${jid}`;
  const qc = useQueryClient();
  const [automatic, setAutomatic] = useState(true),
    [generate, setGenerate] = useState(false);
  const [formatAI, setFormatAI] = useState(true);
  const [analyzeAgain, setAnalyzeAgain] = useState(false);
  const [extractionOpen, setExtractionOpen] = useState(false);
  const [mode, setMode] = useState("standard"),
    [start, setStart] = useState(1),
    [end, setEnd] = useState(pageCount),
    [model, setModel] = useState("");
  const config = useQuery<{
    models: { id: string; model_id: string; provider_id: string }[];
    roles: Record<string, string>;
    active_profiles: Record<string, string>;
    providers: { id: string; base_url: string }[];
  }>({ queryKey: ["ai-config-import"], queryFn: () => api("/ai/config") });
  const selected = config.data?.models.find(
    (m) => m.id === (model || config.data?.roles.text),
  );
  const profile = selected && config.data?.active_profiles[selected.id];
  const answerModel = config.data?.models.find(
    (m) => m.id === config.data?.roles.answer,
  );
  const answerProfile =
    answerModel && config.data?.active_profiles[answerModel.id];
  const provider = config.data?.providers.find(
    (p) => p.id === selected?.provider_id,
  );
  const answerProvider = config.data?.providers.find(
    (p) => p.id === answerModel?.provider_id,
  );
  const auto = automatic && !revision && start === 1 && end === pageCount;
  const analyze = () =>
    run(async () => {
      setAnalyzeAgain(false);
      if (start < 1 || end < start || end > pageCount)
        throw new Error("请选择有效的页码范围");
      if (!selected || !profile || (auto && generate && !answerProfile))
        throw Error("请选择可用模型");
      if (revision && separate) {
        const result = await post("/v3/imports/" + jid + "/reanalyze", {
          document_version: documentVersion,
          expected_revision: revision,
          first_page: start,
          last_page: end,
          mode,
          model_id: selected.id,
          profile,
          operation,
        });
        await qc.invalidateQueries({ queryKey: ["imports"] });
        navigate("/workspace/import/" + result.import_id);
        return;
      }
      const r = await post(path + "/analyze", {
        mode,
        model_id: model || null,
        model_profile: profile,
        first_page: start,
        last_page: end,
        expected_revision: revision,
        automatic: auto,
        format_ai: auto && formatAI,
        parallel: auto,
        generate_missing: auto && generate,
        answer_model: auto && generate ? answerModel?.id : null,
        answer_profile: auto && generate ? answerProfile : null,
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
                <label>
                  <input
                    type="checkbox"
                    checked={formatAI}
                    onChange={(e) => setFormatAI(e.target.checked)}
                  />{" "}
                  允许向拆题模型再次发送复杂或异常片段，进行 Markdown 审查和修复
                </label>
                <label>
                  <input
                    type="checkbox"
                    checked={generate}
                    onChange={(e) => setGenerate(e.target.checked)}
                  />
                  生成缺失答案（单独计费，
                  {config.data?.roles.answer || "未绑定答案模型"}）
                </label>
              </>
            )}
            {selected && provider && (
              <p>
                提交后，将第 {start === end ? start : start + "–" + end} 页的文字、分类、标签及别名发送至{" "}
                {provider.id} / {selected.model_id}（
                {new URL(provider.base_url).host}）。
                {auto && "通过检查的题目自动私有入库，系统可新建分类和标签。"}
                {auto && generate && answerModel && answerProvider && (
                  <>
                    缺失答案的题干将另发至 {answerProvider.id} /{" "}
                    {answerModel.model_id}（
                    {new URL(answerProvider.base_url).host}）。
                  </>
                )}
                模型服务按实际用量计费。
              </p>
            )}
            <Button
              disabled={
                disabled ||
                dirty ||
                !profile ||
                (auto && generate && !answerProfile)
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
          复用已保存的原文，将第 {start} 至 {end}{" "}
          页、必要的相邻上下文及分类发送到{" "}
          {
            config.data?.providers.find((p) => p.id === selected?.provider_id)
              ?.base_url
          }{" "}
          / {selected?.model_id}。可能产生费用。新结果需要校对后入库。
        </p>
        <label>
          <input
            type="checkbox"
            checked={separate}
            onChange={(e) => setSeparate(e.target.checked)}
          />
          另建校对副本，保留原任务的全部修改
        </label>
        {!separate && <p>仅可在当前任务补拆没有关联候选或已入库题目的范围。</p>}
        <Button
          disabled={!selected || disabled || dirty}
          onClick={() => void analyze()}
        >
          重新提交拆题
        </Button>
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
