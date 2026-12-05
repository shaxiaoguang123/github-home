const extensions: Record<string, string> = {
  "image/png": "png",
  "image/jpeg": "jpg",
  "image/webp": "webp",
  "application/pdf": "pdf",
  "application/vnd.openxmlformats-officedocument.wordprocessingml.document":
    "docx",
  "text/markdown": "md",
  "text/plain": "txt",
};

function named(blob: Blob, index: number) {
  const ext = extensions[blob.type];
  const name = blob instanceof File ? blob.name : "";
  if (name && /\.[^.]+$/.test(name)) return blob as File;
  return new File(
    [blob],
    (name || "粘贴-" + Date.now() + "-" + (index + 1)) + (ext ? "." + ext : ""),
    { type: blob.type },
  );
}

export function pastedFiles(data: DataTransfer) {
  const files = Array.from(data.files);
  if (!files.length)
    for (const item of Array.from(data.items || [])) {
      if (item.kind !== "file") continue;
      const file = item.getAsFile();
      if (file) files.push(file);
    }
  return files.map(named);
}

// The async clipboard API often exposes a copied file as plain text (its path).
// Never upload that representation. Native paste preserves the actual file.
export async function readClipboardFiles() {
  const items = await navigator.clipboard.read();
  const files: File[] = [];
  for (const item of items) {
    const type = item.types.find((t) => t in extensions && t !== "text/plain");
    if (type) files.push(named(await item.getType(type), files.length));
  }
  return files;
}
