import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { api, refresh } from "../lib/api";
import { transfer, type PendingFile } from "../lib/intake";
import { errorToast, toast } from "../lib/store";
import { Button, ErrorState } from "./ui";
export function PendingUploads() {
  const base = "/v3/imports/uploads";
  const q = useQuery({
    queryKey: ["pending-uploads"],
    queryFn: () => api<PendingFile[]>(base),
    refetchOnMount: "always",
  });
  const [busy, set] = useState(false),
    [progress, update] = useState(0);
  if (q.isError) return <ErrorState error={q.error} />;
  if (!q.data?.length) return null;
  return (
    <section className="panel">
      <h2>继续未完成的上传</h2>
      <p>重新选择相同文件，核对摘要后从已接收的位置继续。保留本批原有授权。</p>
      {busy && <progress aria-label="续传进度" max={100} value={progress} />}
      {q.data.map((r) => (
        <div key={r.id} className="dispatch-row">
          <span>
            {r.name} · {Math.floor((r.received * 100) / r.size)}% ·{" "}
            {r.models.join(" / ") || "本地解析"}
            {r.table_model && " · 本批允许发送表格裁图至 " + r.table_model}
          </span>
          <input
            aria-label={"续传 " + r.name}
            type="file"
            disabled={busy}
            onChange={async (e) => {
              const f = e.target.files?.[0];
              e.target.value = "";
              if (!f) return;
              set(true);
              update(0);
              try {
                await transfer(f, r, null, update, () => false);
                toast("续传完成");
              } catch (err) {
                errorToast(err);
              } finally {
                set(false);
                void refresh("pending-uploads", "imports", "files");
              }
            }}
          />
          <Button
            variant="ghost"
            disabled={busy}
            onClick={async () => {
              if (!confirm("移除未完成的上传和暂存分块？不会删除原文件。"))
                return;
              try {
                await api(base + "/" + r.id, { method: "DELETE" });
                await q.refetch();
              } catch (e) {
                errorToast(e);
              }
            }}
          >
            移除暂存
          </Button>
        </div>
      ))}
    </section>
  );
}
