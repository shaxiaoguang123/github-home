import { useLayoutEffect, useRef, useState } from "react";
import katex, { type KatexOptions } from "katex";
import "katex/dist/katex.min.css";
import { Button, Modal } from "../ui";

export type FormulaKind = "inline" | "block";

export const mathOptions: KatexOptions = {
  trust: false,
  maxExpand: 100,
  maxSize: 20,
};

export function FormulaEditor({
  kind,
  initial,
  close,
  save,
}: {
  kind: FormulaKind;
  initial: string;
  close: () => void;
  save: (latex: string) => void;
}) {
  const [value, setValue] = useState(initial);
  const [valid, setValid] = useState(false);
  const preview = useRef<HTMLDivElement>(null);
  const latex = value.trim();
  useLayoutEffect(() => {
    const target = preview.current;
    if (!target) return;
    target.textContent = "";
    if (!latex || latex.includes("$") || (kind === "inline" && latex.includes("\n"))) {
      setValid(false);
      return;
    }
    try {
      katex.render(latex, target, {
        ...mathOptions,
        displayMode: kind === "block",
        throwOnError: true,
      });
      setValid(true);
    } catch {
      target.textContent = "";
      setValid(false);
    }
  }, [kind, latex]);

  return (
    <Modal
      open
      onOpenChange={(open) => !open && close()}
      title={kind === "inline" ? "行内公式" : "块级公式"}
      description="输入 LaTeX，预览会随输入更新。"
    >
      <form
        onSubmit={(event) => {
          event.preventDefault();
          if (valid) save(latex);
        }}
      >
        <label>
          LaTeX
          <textarea
            className="mono"
            rows={kind === "block" ? 5 : 2}
            maxLength={4096}
            value={value}
            onChange={(event) => setValue(event.target.value)}
            aria-describedby="formula-status"
          />
        </label>
        <div className="v3-formula-preview" ref={preview} aria-label="公式预览" />
        <small id="formula-status" className="muted" role="status">
          {latex && !valid ? "请检查 LaTeX。公式内容无需添加美元符号。" : ""}
        </small>
        <div className="modal-actions">
          <Button type="button" variant="secondary" onClick={close}>取消</Button>
          <Button type="submit" disabled={!valid}>应用公式</Button>
        </div>
      </form>
    </Modal>
  );
}
