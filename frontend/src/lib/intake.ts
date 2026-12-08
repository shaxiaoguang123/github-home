import { api, post, upload } from "./api";
const base = "/v3/imports",
  chunk = 1024 * 1024;
export type PendingFile = {
  id: number;
  batch: string;
  name: string;
  sha256: string;
  size: number;
  received: number;
  import_id: number | null;
  duplicate: boolean;
  models: string[];
  table_model?: string | null;
};
export function operationId() {
  if (crypto.randomUUID) return crypto.randomUUID();
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  bytes[6] = (bytes[6] & 15) | 64;
  bytes[8] = (bytes[8] & 63) | 128;
  return hex(bytes).replace(/^(.{8})(.{4})(.{4})(.{4})(.*)$/, "$1-$2-$3-$4-$5");
}
function hex(bytes: Uint8Array) {
  return Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
}
async function hash(blob: Blob) {
  if (!crypto.subtle) throw Error("续传需要 HTTPS 或本机访问");
  return hex(
    new Uint8Array(
      await crypto.subtle.digest("SHA-256", await blob.arrayBuffer()),
    ),
  );
}
export async function manifest(files: File[], path: string) {
  if (!crypto.subtle) return [];
  const params = new URLSearchParams(path.split("?")[1]);
  const batch = params.get("batch") || operationId();
  params.delete("batch");
  const automatic = params.has("model")
    ? {
        ...Object.fromEntries(params),
        parallel: params.get("parallel") === "true",
        format_ai: params.get("format_ai") === "true",
        ...(params.has("semantic_duplicates") && { semantic_duplicates: params.get("semantic_duplicates") === "true" }),
      }
    : null;
  const entries = [];
  for (const f of files)
    entries.push({ name: f.name, size: f.size, sha256: await hash(f) });
  return post<PendingFile[]>(base + "/batches", {
    batch,
    automatic,
    files: entries,
  });
}
export async function transfer(
  file: File,
  row: PendingFile | undefined,
  path: string | null,
  progress: (n: number) => void,
  paused: () => boolean,
) {
  if (path && (!row || file.size <= chunk))
    return upload(file, path, progress, row?.id);
  if (!row) throw Error("缺少上传清单");
  if (!path && (file.size !== row.size || (await hash(file)) !== row.sha256))
    throw Error("文件内容不同，请重新选择同一份原文件");
  const url = base + "/uploads/" + row.id;
  for (let offset = row.received; offset < file.size; offset += chunk) {
    if (paused()) return null;
    const part = file.slice(offset, offset + chunk),
      body = new FormData();
    body.append("file", part, "part");
    const saved = await api<PendingFile>(
      url + "/part?offset=" + offset + "&sha256=" + (await hash(part)),
      { method: "PUT", body },
    );
    progress(Math.round((saved.received * 100) / file.size));
  }
  return paused() ? null : post(url + "/finish");
}
