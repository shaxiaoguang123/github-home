import path from "node:path";

export function evidencePath(...parts: string[]) {
  return path.resolve(process.env.E2E_EVIDENCE_DIR || "../docs/testing", ...parts);
}
