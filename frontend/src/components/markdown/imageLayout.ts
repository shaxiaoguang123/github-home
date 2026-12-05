export interface ImageLayout {
  width: number;
  align: "left" | "center" | "right";
  caption: string;
}
export function layout(value: unknown): ImageLayout {
  const row = (value || {}) as Partial<ImageLayout>;
  return {
    width:
      typeof row.width === "number"
        ? Math.min(100, Math.max(20, row.width))
        : 100,
    align: row.align === "left" || row.align === "right" ? row.align : "center",
    caption: typeof row.caption === "string" ? row.caption : "",
  };
}
export function imageStyle(row: ImageLayout) {
  return {
    display: "block",
    width: row.width + "%",
    marginLeft: row.align === "left" ? "0" : "auto",
    marginRight: row.align === "right" ? "0" : "auto",
  };
}
