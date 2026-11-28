import { Plus, Trash2, ChevronUp, ChevronDown } from "lucide-react";
import { defaultNavigation } from "../lib/navigation";
import { Button, IconButton, Field } from "./ui";
export function ConfigurationExtras({
  value,
  onChange,
}: {
  value: Record<string, any>;
  onChange: (key: string, value: any) => void;
}) {
  const navigation = Array.isArray(value.navigation) ? value.navigation : [];
  function navChange(key: string, field: string, newValue: any) {
    const existing = navigation.find((n: any) => n.key === key) ||
      defaultNavigation.find((n) => n.key === key) || {
        key,
        label: "",
        url: "",
      };
    const next = { ...existing, [field]: newValue };
    onChange(
      "navigation",
      navigation.some((n: any) => n.key === key)
        ? navigation.map((n: any) => (n.key === key ? next : n))
        : [...navigation, next],
    );
  }
  const extras = navigation.filter(
    (n: any) => !defaultNavigation.some((d) => d.key === n.key),
  );
  return (
    <>
      <section className="settings-section">
        <div className="settings-section-title">
          <h2>工作台布局与时间范围</h2>
          <p>设置各区域宽度，以及热力图与汇总数据使用的时间范围。</p>
        </div>
        <div className="settings-section-body">
          <Field label="工作台统计时间范围">
            <select
              value={value.dashboard_range || 365}
              onChange={(e) =>
                onChange("dashboard_range", Number(e.target.value))
              }
            >
              <option value={7}>最近 7 天</option>
              <option value={30}>最近 30 天</option>
              <option value={90}>最近 90 天</option>
              <option value={365}>最近一年</option>
            </select>
          </Field>
          <div className="configuration-size-grid">
            {Object.entries({
              today: "今日任务",
              reviews: "主动回忆",
              heatmap: "学习热力图",
              goals: "学习目标",
              recent: "最近学习",
            }).map(([key, label]) => (
              <Field key={key} label={`${label}区域宽度`}>
                <select
                  value={
                    value.dashboard_sizes?.[key] ||
                    (key === "heatmap" ? "wide" : "normal")
                  }
                  onChange={(e) =>
                    onChange("dashboard_sizes", {
                      ...value.dashboard_sizes,
                      [key]: e.target.value,
                    })
                  }
                >
                  <option value="normal">常规宽度</option>
                  <option value="wide">整行宽度</option>
                </select>
              </Field>
            ))}
          </div>
        </div>
      </section>
      <section className="settings-section">
        <div className="settings-section-title">
          <h2>页面与导航名称</h2>
          <p>为公开页面设置标题，也可以调整导航文字、图标与地址。</p>
        </div>
        <div className="settings-section-body">
          {defaultNavigation
            .filter((n) => n.key !== "home")
            .map((n) => {
              const override = navigation.find((o: any) => o.key === n.key);
              return (
                <div className="configuration-nav-row" key={n.key}>
                  <strong>{n.label}</strong>
                  <div className="form-row">
                    <Field label={`${n.label}页面标题`}>
                      <input
                        value={value.page_titles?.[n.key] || ""}
                        placeholder={n.label}
                        onChange={(e) =>
                          onChange("page_titles", {
                            ...value.page_titles,
                            [n.key]: e.target.value,
                          })
                        }
                      />
                    </Field>
                    <Field label={`${n.label}导航文字`}>
                      <input
                        value={override?.label ?? n.label}
                        onChange={(e) =>
                          navChange(n.key, "label", e.target.value)
                        }
                      />
                    </Field>
                    <Field label={`${n.label}导航图标`}>
                      <select
                        value={override?.icon || ""}
                        onChange={(e) =>
                          navChange(n.key, "icon", e.target.value)
                        }
                      >
                        <option value="">仅文字</option>
                        <option value="book">书本</option>
                        <option value="code">代码</option>
                        <option value="folder">项目</option>
                        <option value="user">个人</option>
                        <option value="link">外链</option>
                      </select>
                    </Field>
                  </div>
                </div>
              );
            })}
        </div>
      </section>
      <section className="settings-section">
        <div className="settings-section-title">
          <h2>自定义导航链接</h2>
          <p>支持安全的 HTTPS 外部链接，或已经发布的自定义页面地址。</p>
        </div>
        <div className="settings-section-body">
          {extras.map((n: any, index: number) => (
            <div className="configuration-nav-row" key={n.key}>
              <div className="form-row">
                <Field label={`自定义链接 ${index + 1} 名称`}>
                  <input
                    value={n.label}
                    onChange={(e) => navChange(n.key, "label", e.target.value)}
                  />
                </Field>
                <Field label={`自定义链接 ${index + 1} 地址`}>
                  <input
                    value={n.url}
                    placeholder="/pages/12 或 https://…"
                    onChange={(e) => navChange(n.key, "url", e.target.value)}
                  />
                </Field>
              </div>
              <div className="row-actions">
                <label className="checkbox-field">
                  <input
                    type="checkbox"
                    checked={n.enabled !== false}
                    onChange={(e) =>
                      navChange(n.key, "enabled", e.target.checked)
                    }
                  />
                  显示链接
                </label>
                <IconButton
                  label="上移自定义链接"
                  disabled={index === 0}
                  onClick={() => {
                    const all = [...navigation],
                      a = all.findIndex((x: any) => x.key === n.key),
                      b = all.findIndex(
                        (x: any) => x.key === extras[index - 1].key,
                      );
                    [all[a], all[b]] = [all[b], all[a]];
                    onChange("navigation", all);
                  }}
                >
                  <ChevronUp size={15} />
                </IconButton>
                <IconButton
                  label="下移自定义链接"
                  disabled={index === extras.length - 1}
                  onClick={() => {
                    const all = [...navigation],
                      a = all.findIndex((x: any) => x.key === n.key),
                      b = all.findIndex(
                        (x: any) => x.key === extras[index + 1].key,
                      );
                    [all[a], all[b]] = [all[b], all[a]];
                    onChange("navigation", all);
                  }}
                >
                  <ChevronDown size={15} />
                </IconButton>
                <IconButton
                  label="删除自定义链接"
                  onClick={() =>
                    onChange(
                      "navigation",
                      navigation.filter((x: any) => x.key !== n.key),
                    )
                  }
                >
                  <Trash2 size={15} />
                </IconButton>
              </div>
            </div>
          ))}
          <Button
            variant="secondary"
            size="sm"
            onClick={() =>
              onChange("navigation", [
                ...navigation,
                {
                  key: "custom_" + Date.now(),
                  module: "pages",
                  label: "新的链接",
                  url: "",
                  icon: "link",
                  enabled: true,
                },
              ])
            }
          >
            <Plus size={15} />
            添加自定义导航
          </Button>
        </div>
      </section>
    </>
  );
}
