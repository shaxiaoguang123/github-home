import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { api, ApiError, post, refresh } from "../lib/api";
import { errorToast, toast } from "../lib/store";
import { Button, ErrorState, Loading, Modal } from "./ui";
import "./OcrReplay.css";

export type OcrReplayState = {
  page: number;
  first_page: number;
  last_page: number;
  reidentify: number[];
  seed_version: string;
  job_id?: number;
};

type Model = { destination: string; model: string };
type Offer = Pick<OcrReplayState, "first_page" | "last_page" | "reidentify"> & {
  expected: string;
  protected: number;
  models: { text: Model; review: Model };
};

export function pageRange(first: number, last: number) {
  return first === last ? `第 ${first} 页` : `第 ${first} 至 ${last} 页`;
}

export function OcrReplayAction({
  jid,
  page,
  busy,
  resume = false,
}: {
  jid: number;
  page: number;
  busy?: boolean;
  resume?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const [sending, setSending] = useState(false);
  const navigate = useNavigate();
  const path = `/v3/imports/${jid}/page-replay`;
  const proposal = useQuery({
    queryKey: ["ocr-replay", jid, page],
    queryFn: () => api<Offer>(path + "?page=" + page),
    enabled: open,
    retry: false,
  });
  const plan = proposal.data;
  const action = resume ? "确认发送新版原文" : "重识别并复核";

  async function send() {
    if (!plan || sending || proposal.isFetching) return;
    setSending(true);
    try {
      const result = await post<{ import_id: number }>(path, {
        page,
        expected: plan.expected,
      });
      setOpen(false);
      toast(resume ? "新版原文已排队拆题" : "校对副本已排队重识别");
      if (result.import_id !== jid)
        navigate("/workspace/import/" + result.import_id);
      await refresh("import", "imports", "import-task", "monitor");
    } catch (err) {
      errorToast(err);
      if (err instanceof ApiError && err.status === 409)
        void proposal.refetch();
    } finally {
      setSending(false);
    }
  }

  return (
    <>
      <Button
        variant="secondary"
        size="sm"
        disabled={busy}
        onClick={(event) => {
          event.currentTarget.focus();
          setOpen(true);
        }}
      >
        {action}
      </Button>
      <Modal open={open} onOpenChange={setOpen} title={action}>
        {proposal.isError ? (
          <ErrorState error={proposal.error} />
        ) : !plan ? (
          <Loading />
        ) : (
          <>
            <ol className="ocr-replay-stages">
              <li>
                <strong>本地识别</strong>
                <span>
                  {plan.reidentify.length
                    ? `重识别第 ${plan.reidentify.join("、")} 页，复用其余页`
                    : "复用已保存的新版原文"}
                </span>
              </li>
              <li>
                <strong>拆题与归类</strong>
                <span>
                  发送{pageRange(plan.first_page, plan.last_page)}
                  的文字、版面位置和分类信息
                </span>
                <small>
                  {plan.models.text.model} · {plan.models.text.destination}
                </small>
              </li>
              <li>
                <strong>独立复核</strong>
                <span>核对同一范围内的候选题、答案和出处</span>
                <small>
                  {plan.models.review.model} · {plan.models.review.destination}
                </small>
              </li>
              <li>
                <strong>Markdown 审查</strong>
                <span>
                  需要模型整理时，将该题的 Markdown 草稿和检查信息发给拆题模型
                </span>
              </li>
            </ol>
            <p className="muted">
              原页图片在本地处理。
              {plan.protected > 0 &&
                `原任务中关联这段原文的 ${plan.protected} 道题保留。`}
              由你在校对副本确认入库，模型调用可能计费。
            </p>
            <div className="modal-actions">
              <Button
                variant="secondary"
                disabled={sending}
                onClick={() => setOpen(false)}
              >
                取消
              </Button>
              <Button
                busy={sending}
                disabled={proposal.isFetching}
                onClick={() => void send()}
              >
                {resume ? "开始拆题与复核" : "新建副本并继续"}
              </Button>
            </div>
          </>
        )}
      </Modal>
    </>
  );
}
