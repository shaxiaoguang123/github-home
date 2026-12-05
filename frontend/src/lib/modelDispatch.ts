import { post } from "./api";
export async function resumeModel(id: number, attempt: number, error: string) {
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
