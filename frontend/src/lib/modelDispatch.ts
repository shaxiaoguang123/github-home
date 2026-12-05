import { api, post } from "./api";
export async function resumeModel(id: number, attempt: number, error: string) {
  if (error === "profile_changed") {
    const path = "/v3/ai/jobs/" + id;
    const v = await api<{
      old: string;
      new: string;
      remaining: number;
      vision: boolean;
      expected: string;
      source: number | null;
    }>(path + "/destination");
    if (
      !window.confirm(
        `任务 #${id}${v.source ? " · 资料 #" + v.source : ""} 的模型配置已变化。\n原服务 ${v.old}\n当前服务 ${v.new}\n允许将剩余 ${v.remaining} 个处理单元及必要上下文${v.vision ? "（可能包含图片）" : ""}按原任务范围发送给当前服务？`,
      )
    )
      return;
    return post(path + "/reauthorize", { expected: v.expected });
  }
  if (error !== "result_unknown") return post("/ai/jobs/" + id + "/resume");
  if (
    !window.confirm(
      "上次请求可能已计费。确认只重发任务 #" +
        id +
        " 未收到结果的这一次请求？已保存的结果会保留。",
    )
  )
    return;
  return post("/v3/ai/jobs/" + id + "/resend", {
    attempt,
    confirm_possible_charge: true,
  });
}
