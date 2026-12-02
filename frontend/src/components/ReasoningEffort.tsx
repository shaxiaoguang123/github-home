import { useId } from "react";

const labels: Record<string, string> = {
  none: "关闭",
  minimal: "最低",
  low: "低",
  medium: "中",
  high: "高",
  xhigh: "很高",
  max: "最高",
};

export function effortLabel(level: string | null | undefined) {
  return level ? (labels[level] ?? level) : "服务商默认";
}

export function ReasoningEffort({
  levels,
  value,
  onChange,
  disabled = false,
}: {
  levels: string[];
  value: string | null;
  onChange: (value: string | null) => void;
  disabled?: boolean;
}) {
  const group = useId();
  return (
    <fieldset className="effort-field" disabled={disabled}>
      <legend>推理强度</legend>
      <div className="effort-choices">
        {[null, ...levels].map((level) => (
          <label key={level ?? "default"} className="effort-choice">
            <input
              type="radio"
              name={group}
              value={level ?? ""}
              checked={value === level}
              aria-label={
                level ? effortLabel(level) + " " + level : "服务商默认"
              }
              onChange={() => onChange(level)}
            />
            <span>
              {effortLabel(level)}
              {level && <small lang="en">{level}</small>}
            </span>
          </label>
        ))}
      </div>
      {!levels.length && (
        <p className="model-hint">
          暂未收录此模型的可设档位，将使用服务商默认设置。
        </p>
      )}
    </fieldset>
  );
}
