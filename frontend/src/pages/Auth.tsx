import { useState } from "react";
import { Link, useNavigate, useLocation } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { z } from "zod";
import { Feather, LockKeyhole } from "lucide-react";
import { api, post, queryClient } from "../lib/api";
import { Button, Field, ErrorState } from "../components/ui";
import { Brand, ThemeToggle } from "../components/Layout";
const schema = z.object({
  username: z.string().min(2, "用户名至少 2 个字符").max(80),
  password: z.string().min(10, "密码至少 10 个字符").max(1024),
});
export default function Auth() {
  const q = useQuery({
    queryKey: ["auth-status"],
    queryFn: () => api("/auth/status"),
  });
  const setup = q.data && !q.data.initialized;
  const nav = useNavigate(),
    loc = useLocation();
  const [busy, setBusy] = useState(false),
    [serverError, setServerError] = useState("");
  const {
    register,
    handleSubmit,
    formState: { errors },
  } = useForm<z.infer<typeof schema>>({ resolver: zodResolver(schema) });
  async function submit(values: z.infer<typeof schema>) {
    if (!q.data || busy) return;
    setBusy(true);
    setServerError("");
    try {
      const user = await post(setup ? "/auth/setup" : "/auth/login", values);
      queryClient.setQueryData(["auth"], user);
      nav((loc.state as any)?.from || "/workspace");
    } catch (e) {
      setServerError(e instanceof Error ? e.message : "登录失败");
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="auth-page">
      <header>
        <Link to="/">
          <Brand />
        </Link>
        <ThemeToggle />
      </header>
      <div className="auth-layout">
        <section className="auth-editorial">
          <span className="eyebrow">YOUR OWN QUIET CORNER</span>
          <h1>
            在这里，
            <br />
            把知识留给
            <br />
            <em>未来的自己。</em>
          </h1>
          <div className="auth-illustration">
            <Feather size={90} strokeWidth={0.8} />
            <span>ONE PAGE AT A TIME</span>
          </div>
          <p>
            笔记、计划与每一次新的理解，
            <br />
            都在属于你的学习空间里。
          </p>
        </section>
        <section className="auth-card">
          <div className="auth-lock">
            <LockKeyhole size={23} />
          </div>
          <h2>
            {q.isLoading
              ? "正在连接学习空间"
              : setup
                ? "开启你的学习空间"
                : "欢迎回来"}
          </h2>
          <p>
            {setup
              ? "创建唯一的管理员账号，开始记录与学习。"
              : "登录后，继续今天的探索。"}
          </p>
          {q.isError && (
            <ErrorState error={q.error} retry={() => void q.refetch()} />
          )}
          <form onSubmit={handleSubmit(submit)}>
            <Field label="用户名">
              <input
                autoComplete="username"
                {...register("username")}
                placeholder="输入用户名"
                aria-invalid={!!errors.username}
                aria-describedby={
                  errors.username ? "auth-username-error" : undefined
                }
              />
              {errors.username && (
                <span
                  id="auth-username-error"
                  className="form-error"
                  role="alert"
                >
                  {errors.username.message}
                </span>
              )}
            </Field>
            <Field
              label="密码"
              hint={setup ? "至少 10 个字符，请使用独立的强密码。" : undefined}
            >
              <input
                type="password"
                autoComplete={setup ? "new-password" : "current-password"}
                {...register("password")}
                placeholder="输入密码"
                aria-invalid={!!errors.password}
                aria-describedby={
                  errors.password ? "auth-password-error" : undefined
                }
              />
              {errors.password && (
                <span
                  id="auth-password-error"
                  className="form-error"
                  role="alert"
                >
                  {errors.password.message}
                </span>
              )}
            </Field>
            {serverError && (
              <div className="inline-error" role="alert">
                {serverError}
              </div>
            )}
            <Button
              type="submit"
              busy={busy}
              className="full-width"
              disabled={!q.data || q.isLoading || q.isError}
            >
              {setup ? "创建我的空间" : "登录"}
            </Button>
          </form>
          <div className="auth-note">
            <span />
            仅个人使用 · 数据保存在本地
          </div>
          <Link to="/" className="text-link">
            返回公开主页
          </Link>
        </section>
      </div>
    </div>
  );
}
