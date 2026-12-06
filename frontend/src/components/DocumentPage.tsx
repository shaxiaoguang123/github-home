import { useState } from "react";
import "./DocumentPage.css";

export const scanLayoutLabels = {
  transcription_noise: "扫描文字层杂点",
  duplicate_transcription: "重复识别",
  printed_folio: "印刷页码或页眉",
};

export interface IRPage {
  page: number;
  recognition_failed?: boolean;
  width_px: number | null;
  height_px: number | null;
  preview_id: string | null;
  preview_url: string | null;
}
export interface IRBlock {
  id: string;
  page: number;
  order: number;
  kind: string;
  raw_text: string;
  scan_layout?: keyof typeof scanLayoutLabels;
  scan_spaces?: number[];
  chapter_path: string[];
  regions: { page: number; preview_id: string; polygon: [number, number][] }[];
}
export interface DocumentIR {
  schema_version: number;
  document_id: number;
  document_version: string;
  file_sha256: string;
  pages: IRPage[];
  blocks: IRBlock[];
}

export function DocumentPage({
  page,
  blocks,
  selectedIds,
  onSelect,
  zoom = 100,
  tones = {},
}: {
  page: IRPage;
  blocks: IRBlock[];
  selectedIds?: string[];
  onSelect?: (id: string) => void;
  zoom?: number;
  tones?: Record<string, "question" | "answer" | "code">;
}) {
  const [picked, setPicked] = useState("");
  const ids = selectedIds ?? [picked];
  const local = blocks.filter(
    (b) => b.page === page.page || b.regions.some((r) => r.page === page.page),
  );
  const choose = (id: string) => {
    setPicked(id);
    onSelect?.(id);
  };
  const active = local.find((b) => b.id === ids[0]) || local.find((b) => ids.includes(b.id));
  return (
    <div className="document-reader">
      {page.recognition_failed && (
        <p className="form-hint">第 {page.page} 页识别失败，可从资料详情重试。</p>
      )}
      <div className="import-image-scroll">
        {page.preview_url && page.width_px && page.height_px ? (
          <div className="document-sheet" style={{ width: zoom + "%" }}>
            <img
              src={page.preview_url}
              width={page.width_px}
              height={page.height_px}
              alt={`原始资料第 ${page.page} 页`}
            />
            <svg
              viewBox="0 0 1 1"
              preserveAspectRatio="none"
              aria-hidden="true"
            >
              {local.flatMap((b) =>
                b.regions
                  .filter(
                    (r) =>
                      r.page === page.page && r.preview_id === page.preview_id,
                  )
                  .map((r, i) => (
                    <polygon
                      key={b.id + ":" + i}
                      data-source-block={b.id}
                      className={ids.includes(b.id) ? "selected" : ""}
                      data-tone={
                        tones[b.id] || (b.kind === "code" ? "code" : "answer")
                      }
                      points={r.polygon.map((p) => p.join(",")).join(" ")}
                      onClick={() => choose(b.id)}
                    >
                      <title>{b.raw_text.slice(0, 120)}</title>
                    </polygon>
                  )),
              )}
            </svg>
          </div>
        ) : (
          <div className="document-text" style={{ fontSize: zoom + "%" }}>
            {local.map((b) => (
              <button
                type="button"
                key={b.id}
                data-source-block={b.id}
                aria-pressed={ids.includes(b.id)}
                onClick={() => choose(b.id)}
              >
                {b.raw_text}
              </button>
            ))}
          </div>
        )}
      </div>
      {local.length > 0 && (
        <label className="document-block-choice">
          原文定位
          <select
            aria-label="原文定位"
            value={active?.id || ""}
            onChange={(e) => choose(e.target.value)}
          >
            <option value="">选择文字块</option>
            {local.map((b) => (
              <option value={b.id} key={b.id}>
                {b.order}. {b.raw_text.slice(0, 80)}
              </option>
            ))}
          </select>
        </label>
      )}
      {active && (
        <p className="document-selection" aria-live="polite">
          {active.raw_text}
          {active.scan_layout && (
            <>
              <br />
              <small className="muted">
                {scanLayoutLabels[active.scan_layout]}
              </small>
            </>
          )}
          {!!active.scan_spaces?.length && (
            <>
              <br />
              <small className="muted">
                Markdown 已按原图恢复 {active.scan_spaces.length} 处空格
              </small>
            </>
          )}
        </p>
      )}
    </div>
  );
}
