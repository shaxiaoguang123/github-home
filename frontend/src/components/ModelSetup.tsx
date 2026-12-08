import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ReasoningEffort } from "./ReasoningEffort";
import { useDebounce } from "../lib/hooks";
import {
  Aperture,
  ArrowLeft,
  Asterisk,
  Cable,
  Check,
  ChevronRight,
  Eye,
  EyeOff,
  FileInput,
  ListFilter,
  LockKeyhole,
  Plus,
  Server,
  Sparkles,
  Terminal,
} from "lucide-react";
import { api, post, put } from "../lib/api";
import { Button, Field } from "./ui";

export interface Provider {
  id: string;
  name: string;
  protocol: string;
  base_url: string;
  credential_ref: string;
  enabled: boolean;
}
export interface Model {
  id: string;
  provider_id: string;
  model_id: string;
  capabilities: string[];
  reasoning_effort?: string | null;
}
export interface Registry {
  providers: Provider[];
  models: Model[];
  roles: Record<string, string>;
  configured: Record<string, boolean>;
  observations: Record<string, Record<string, any>>;
  active_profiles?: Record<string, string>;
  reasoning_options: Record<string, string[]>;
}
export const protocols: Record<string, string> = {
  openai_compatible: "OpenAI Chat Completions",
  openai_responses: "OpenAI Responses",
  anthropic: "Anthropic Messages",
  gemini: "Google Gemini",
};

const presets = {
  openai: {
    name: "OpenAI",
    protocol: "openai_responses",
    base_url: "https://api.openai.com/v1",
    variable: "OPENAI_API_KEY",
  },
  anthropic: {
    name: "Anthropic",
    protocol: "anthropic",
    base_url: "https://api.anthropic.com",
    variable: "ANTHROPIC_API_KEY",
  },
  gemini: {
    name: "Google Gemini",
    protocol: "gemini",
    base_url: "https://generativelanguage.googleapis.com",
    variable: "GEMINI_API_KEY",
  },
  local: {
    name: "本机兼容服务",
    protocol: "openai_compatible",
    base_url: "http://127.0.0.1:11434/v1",
    variable: "",
  },
  custom: {
    name: "自定义兼容服务",
    protocol: "openai_compatible",
    base_url: "",
    variable: "CUSTOM_API_KEY",
  },
};
type Preset = keyof typeof presets;

function validateProvider(provider: Provider) {
  if (!provider.name) throw new Error("请填写服务名称。");
  let url: URL;
  try {
    url = new URL(provider.base_url);
  } catch {
    throw new Error("请输入完整的接口地址。");
  }
  const local = ["localhost", "127.0.0.1", "[::1]"].includes(url.hostname);
  if (
    (url.protocol !== "https:" && !(local && url.protocol === "http:")) ||
    url.username ||
    url.password ||
    /[?#\s]/.test(provider.base_url)
  )
    throw new Error(
      "请输入不含密钥、参数或片段的 HTTPS 地址。本机服务也可使用 HTTP。",
    );
  if (provider.credential_ref === "none" && !local)
    throw new Error("免密连接仅适用于本机地址。远程服务请填写 API Key。");
  if (
    provider.credential_ref.startsWith("env:") &&
    !/^env:[A-Z][A-Z0-9_]{1,79}_API_KEY$/.test(provider.credential_ref)
  )
    throw new Error(
      "请填写以 _API_KEY 结尾的大写环境变量名，例如 OPENAI_API_KEY。",
    );
}

const presetIcons = {
  openai: Aperture,
  anthropic: Asterisk,
  gemini: Sparkles,
  local: Terminal,
  custom: Cable,
};
const presetNotes: Record<Preset, string> = {
  openai: "Responses API",
  anthropic: "Messages API",
  gemini: "Gemini API",
  local: "Ollama / LM Studio",
  custom: "兼容接口与中转服务",
};

export function ModelSetup({
  data,
  initialProvider,
  onClose,
  onImport,
  onSaved,
}: {
  data: Registry;
  initialProvider?: string | null;
  onClose?: () => void;
  onImport: () => void;
  onSaved: (config: Registry, message?: string) => void;
}) {
  const initial = data.providers.find(
    (p) => p.id === initialProvider && p.enabled,
  );
  const [connection, setConnection] = useState(
    initial ? "saved:" + initial.id : "openai",
  );
  const [draft, setDraft] = useState({ ...presets.openai });
  const [source, setSource] = useState<"key" | "env">("key");
  const [apiKey, setApiKey] = useState("");
  const [visibleKey, setVisibleKey] = useState(false);
  const [rotating, setRotating] = useState(false);
  const [providerId] = useState(() => "provider-" + crypto.randomUUID());
  const [modelId] = useState(() => "model-" + crypto.randomUUID());
  const [model, setModel] = useState("");
  const [effort, setEffort] = useState<string | null>(null);
  const [catalog, setCatalog] = useState<string[] | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState<"catalog" | "save" | "rotate" | null>(null);
  const existing = data.providers.find((p) => connection === "saved:" + p.id);
  const local = connection === "local";
  const credentialRef =
    source === "env"
      ? "env:" + draft.variable.trim()
      : local && !apiKey.trim()
        ? "none"
        : "direct";
  const provider: Provider = existing ?? {
    id: providerId,
    enabled: true,
    name: draft.name.trim(),
    protocol: draft.protocol,
    base_url: draft.base_url.trim().replace(/\/+$/, ""),
    credential_ref: credentialRef,
  };
  const direct = !existing && credentialRef === "direct";
  const target =
    existing ??
    data.providers.find(
      (p) =>
        p.base_url === provider.base_url &&
        p.protocol === provider.protocol &&
        p.credential_ref === provider.credential_ref,
    ) ??
    provider;
  const remoteModel = model.trim();
  const debouncedModel = useDebounce(remoteModel);
  const levels = useQuery({
    queryKey: ["ai", "reasoning-options", provider.protocol, debouncedModel],
    queryFn: ({ signal }) =>
      api<{ levels: string[] }>("/ai/config/reasoning-options", {
        method: "POST",
        signal,
        body: JSON.stringify({
          protocol: provider.protocol,
          model_id: debouncedModel,
        }),
      }),
    enabled: !!debouncedModel && debouncedModel === remoteModel && !rotating,
    staleTime: Infinity,
  });
  function chooseModel(id: string) {
    if (id.trim() !== remoteModel) setEffort(null);
    setModel(id);
    setError("");
  }
  const Icon = existing ? Server : presetIcons[connection as Preset];
  const directStored = existing?.credential_ref.startsWith("key:");
  const secretHint = existing
    ? existing.credential_ref === "none"
      ? "此服务允许本机免密连接"
      : data.configured[existing.id]
        ? directStored
          ? "已保存在此设备"
          : "已从服务端配置读取"
        : "此设备缺少服务凭据"
    : "";

  function resetResult() {
    setCatalog(null);
    setError("");
  }
  function chooseConnection(value: string) {
    if (connection === value) return;
    setConnection(value);
    if (!value.startsWith("saved:")) setDraft({ ...presets[value as Preset] });
    setSource("key");
    setApiKey("");
    setVisibleKey(false);
    setRotating(false);
    setModel("");
    setEffort(null);
    resetResult();
  }
  function updateDraft(key: keyof typeof draft, value: string) {
    if (key === "protocol") setEffort(null);
    setDraft({ ...draft, [key]: value });
    resetResult();
  }
  async function run(action: "catalog" | "save" | "rotate") {
    setError("");
    setBusy(action);
    try {
      validateProvider(provider);
      if (!target.enabled)
        throw new Error("此服务已停用，请选择已启用的服务。");
      const key = apiKey.trim();
      if ((direct || action === "rotate") && !key)
        throw new Error("请填写服务商提供的 API Key。");
      if (action === "rotate" && existing) {
        const config = await put<Registry>(
          "/ai/config/providers/" + existing.id + "/key",
          { api_key: key, expected_ref: existing.credential_ref },
        );
        setApiKey("");
        setVisibleKey(false);
        onSaved(config, "API Key 已更新");
        return;
      }
      const secret = direct ? { api_key: key } : {};
      if (action === "catalog") {
        setCatalog(null);
        const result = await post<{ models: string[] }>("/ai/config/discover", {
          provider: target,
          ...secret,
        });
        setCatalog(result.models);
        return;
      }
      const remoteId = model.trim();
      if (!remoteId) throw new Error("请填写模型 ID，或从服务商目录中选择。");
      if (
        data.models.some(
          (m) => m.provider_id === target.id && m.model_id === remoteId,
        )
      )
        throw new Error("这项服务已添加该模型，可以在模型库中测试。");
      const entry = {
        id: modelId,
        provider_id: target.id,
        model_id: remoteId,
        ...(effort ? { reasoning_effort: effort } : {}),
      };
      let config: Registry;
      if (direct) {
        config = await post<Registry>("/ai/config/models", {
          provider: target,
          model: entry,
          ...secret,
        });
      } else {
        const request = {
          source: "json",
          conflict: "skip",
          text: JSON.stringify({
            schema_version: 1,
            providers: [target],
            models: [entry],
          }),
        };
        const preview = await post<{ preview_hash: string }>(
          "/ai/config/preview",
          request,
        );
        config = await post<Registry>("/ai/config/confirm", {
          ...request,
          preview_hash: preview.preview_hash,
        });
      }
      setApiKey("");
      setVisibleKey(false);
      onSaved(config);
    } catch (err) {
      setError(err instanceof Error ? err.message : "请求失败，请重试。");
    } finally {
      setBusy(null);
    }
  }

  return (
    <div className="connection-workspace">
      <aside className="connection-rail" aria-label="服务选择">
        <div className="connection-rail-head">
          <h2>服务连接</h2>
        </div>
        <div className="connection-mobile">
          <Field label="服务连接">
            <select
              value={connection}
              disabled={!!busy}
              onChange={(e) => chooseConnection(e.target.value)}
            >
              {data.providers.length > 0 && (
                <optgroup label="已保存">
                  {data.providers.map((p) => (
                    <option
                      key={p.id}
                      value={"saved:" + p.id}
                      disabled={!p.enabled}
                    >
                      {p.name}
                    </option>
                  ))}
                </optgroup>
              )}
              <optgroup label="服务商">
                {Object.entries(presets).map(([id, p]) => (
                  <option key={id} value={id}>
                    {p.name}
                  </option>
                ))}
              </optgroup>
            </select>
          </Field>
        </div>
        <div className="connection-list">
          {data.providers.length > 0 && (
            <>
              <p>已保存</p>
              {data.providers.map((p) => (
                <button
                  key={p.id}
                  type="button"
                  className="connection-choice"
                  aria-label={p.name}
                  aria-describedby={`saved-provider-description-${p.id}`}
                  aria-pressed={connection === "saved:" + p.id}
                  disabled={!!busy || !p.enabled}
                  onClick={() => chooseConnection("saved:" + p.id)}
                >
                  <span className="provider-icon">
                    <Server />
                  </span>
                  <span>
                    <strong>{p.name}</strong>
                    <small id={`saved-provider-description-${p.id}`}>
                      {protocols[p.protocol]}
                    </small>
                  </span>
                  <ChevronRight size={15} />
                </button>
              ))}
            </>
          )}
          <p>新建连接</p>
          {(Object.keys(presets) as Preset[]).map((id) => {
            const Mark = presetIcons[id];
            return (
              <button
                type="button"
                key={id}
                className={"connection-choice provider-" + id}
                aria-label={presets[id].name}
                aria-describedby={`provider-description-${id}`}
                aria-pressed={connection === id}
                disabled={!!busy}
                onClick={() => chooseConnection(id)}
              >
                <span className="provider-icon">
                  <Mark />
                </span>
                <span>
                  <strong>{presets[id].name}</strong>
                  <small id={`provider-description-${id}`}>
                    {presetNotes[id]}
                  </small>
                </span>
                <ChevronRight size={15} />
              </button>
            );
          })}
        </div>
        <button
          type="button"
          className="connection-import"
          onClick={onImport}
          disabled={!!busy}
        >
          <FileInput size={16} />
          导入配置
        </button>
      </aside>
      <form
        className="connection-form"
        onSubmit={(e) => {
          e.preventDefault();
          void run(rotating ? "rotate" : "save");
        }}
      >
        <fieldset disabled={!!busy}>
          <header className="connection-form-head">
            <div
              className={
                "provider-icon large provider-" +
                (existing ? "saved" : connection)
              }
            >
              <Icon aria-hidden="true" />
            </div>
            <div>
              <h2>{provider.name || "自定义服务"}</h2>
              <p>{protocols[provider.protocol]}</p>
            </div>
            {onClose && (
              <Button className="model-back" variant="ghost" onClick={onClose}>
                <ArrowLeft size={15} />
                模型库
              </Button>
            )}
          </header>
          <Field label="Base URL">
            <input
              className="model-id"
              type="url"
              readOnly={!!existing}
              maxLength={512}
              placeholder="https://example.com/v1"
              value={existing?.base_url ?? draft.base_url}
              onChange={(e) => updateDraft("base_url", e.target.value)}
            />
          </Field>
          {existing && !rotating ? (
            <div className="stored-credential">
              <span className="field-label">API Key</span>
              <div className="stored-line">
                <LockKeyhole size={16} />
                <span>{secretHint}</span>
                {directStored && (
                  <button
                    type="button"
                    onClick={() => {
                      setRotating(true);
                      setApiKey("");
                      resetResult();
                    }}
                  >
                    更换密钥
                  </button>
                )}
              </div>
            </div>
          ) : source === "env" ? (
            <Field
              label="密钥环境变量名"
              hint={`在服务器设置此变量，并将 ${/^[A-Z][A-Z0-9_]{1,79}_API_KEY$/.test(draft.variable) ? draft.variable.replace(/_API_KEY$/, "_BASE_URL") : "对应的 *_BASE_URL"} 指向上方地址。`}
            >
              <input
                className="model-id"
                value={draft.variable}
                maxLength={89}
                onChange={(e) => updateDraft("variable", e.target.value)}
              />
            </Field>
          ) : (
            <div className="key-control">
              <Field label="API Key">
                <input
                  className="model-id"
                  type={visibleKey ? "text" : "password"}
                  maxLength={4096}
                  autoComplete="off"
                  spellCheck={false}
                  placeholder={
                    local ? "本机服务可留空" : "粘贴服务商提供的 API Key"
                  }
                  value={apiKey}
                  onChange={(e) => {
                    setApiKey(e.target.value);
                    resetResult();
                  }}
                />
              </Field>
              <button
                type="button"
                aria-label={visibleKey ? "隐藏 API Key" : "显示 API Key"}
                aria-pressed={visibleKey}
                onClick={() => setVisibleKey(!visibleKey)}
              >
                {visibleKey ? <EyeOff size={18} /> : <Eye size={18} />}
              </button>
            </div>
          )}
          {!rotating && (
            <>
              <div className="model-pick">
                <Field label="模型 ID">
                  <input
                    className="model-id"
                    value={model}
                    maxLength={160}
                    onChange={(e) => chooseModel(e.target.value)}
                    placeholder="选择目录中的模型，或输入完整模型 ID"
                    autoComplete="off"
                    spellCheck={false}
                  />
                </Field>
                <Button
                  variant="secondary"
                  className="catalog-button"
                  busy={busy === "catalog"}
                  onClick={() => void run("catalog")}
                >
                  <ListFilter size={16} />
                  获取模型列表
                </Button>
              </div>
              {catalog !== null &&
                (catalog.length ? (
                  <Field
                    label="服务商模型目录"
                    hint={`已读取 ${catalog.length} 个模型，可继续手填其他 ID。`}
                  >
                    <select
                      value={catalog.includes(model) ? model : ""}
                      onChange={(e) => chooseModel(e.target.value)}
                    >
                      <option value="">选择一个模型</option>
                      {catalog.map((id) => (
                        <option key={id} value={id}>
                          {id}
                        </option>
                      ))}
                    </select>
                  </Field>
                ) : (
                  <p role="status" className="model-hint">
                    目录为空，请手动填写模型 ID。
                  </p>
                ))}
              {remoteModel &&
                (debouncedModel !== remoteModel || levels.isPending ? (
                  <p className="model-hint" role="status">
                    正在读取推理强度选项…
                  </p>
                ) : levels.isError ? (
                  <div className="ai-actions" role="alert">
                    <span>暂时无法读取推理强度。</span>
                    <Button
                      variant="secondary"
                      onClick={() => void levels.refetch()}
                    >
                      重试
                    </Button>
                  </div>
                ) : (
                  <ReasoningEffort
                    levels={levels.data.levels}
                    value={effort}
                    onChange={setEffort}
                  />
                ))}
              {!existing && (
                <details className="connection-advanced">
                  <summary>高级设置</summary>
                  <div className="model-section">
                    <div className="ai-grid">
                      <Field label="服务名称">
                        <input
                          value={draft.name}
                          maxLength={100}
                          onChange={(e) => updateDraft("name", e.target.value)}
                        />
                      </Field>
                      <Field label="接口协议">
                        <select
                          value={draft.protocol}
                          onChange={(e) =>
                            updateDraft("protocol", e.target.value)
                          }
                        >
                          {Object.entries(protocols).map(([id, label]) => (
                            <option key={id} value={id}>
                              {label}
                            </option>
                          ))}
                        </select>
                      </Field>
                    </div>
                    <Field label="凭据方式">
                      <select
                        value={source}
                        onChange={(e) => {
                          setSource(e.target.value as "key" | "env");
                          setApiKey("");
                          setVisibleKey(false);
                          resetResult();
                        }}
                      >
                        <option value="key">直接填写 API Key</option>
                        <option value="env">服务端环境变量</option>
                      </select>
                    </Field>
                  </div>
                </details>
              )}
            </>
          )}
          {error && (
            <p className="model-error" role="alert">
              {error}
            </p>
          )}
          <footer className="connection-footer">
            <Button type="submit" busy={busy === "save" || busy === "rotate"}>
              {rotating ? <Check size={16} /> : <Plus size={16} />}{" "}
              {rotating ? "保存新密钥" : "保存模型"}
            </Button>
            {rotating ? (
              <Button
                variant="ghost"
                onClick={() => {
                  setRotating(false);
                  setApiKey("");
                  setVisibleKey(false);
                  resetResult();
                }}
              >
                取消
              </Button>
            ) : (
              !existing &&
              source === "key" && (
                <span>
                  <LockKeyhole size={14} />
                  密钥仅保存在本机
                </span>
              )
            )}
          </footer>
        </fieldset>
      </form>
    </div>
  );
}
