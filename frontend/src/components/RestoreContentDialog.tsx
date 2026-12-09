import { useEffect, useRef, useState } from "react";
import { Button, Modal } from "./ui";
import { errorToast } from "../lib/store";

export function RestoreContentDialog({
  open,
  onOpenChange,
  label,
  canRepublish,
  onRestore,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  label: string;
  canRepublish: boolean;
  onRestore: (republish: boolean) => Promise<void>;
}) {
  const [republish, setRepublish] = useState(false);
  const [busy, setBusy] = useState(false);
  const pending = useRef(false);
  useEffect(() => {
    if (!open) setRepublish(false);
  }, [open]);
  return (
    <Modal
      open={open}
      onOpenChange={(value) => !busy && onOpenChange(value)}
      title="恢复内容"
      description={`将恢复${label}。默认恢复为私有草稿，原有正文、答案及历史记录保留。`}
    >
      {canRepublish && (
        <label className="checkbox-field">
          <input
            type="checkbox"
            checked={republish}
            onChange={(event) => setRepublish(event.target.checked)}
            disabled={busy}
          />
          同时恢复原公开发布状态，访客可能立即看到内容
        </label>
      )}
      <div className="modal-actions">
        <Button
          variant="secondary"
          disabled={busy}
          onClick={() => onOpenChange(false)}
        >
          取消
        </Button>
        <Button
          busy={busy}
          onClick={async () => {
            if (pending.current) return;
            pending.current = true;
            setBusy(true);
            try {
              await onRestore(canRepublish && republish);
              onOpenChange(false);
            } catch (error) {
              errorToast(error);
            } finally {
              pending.current = false;
              setBusy(false);
            }
          }}
        >
          {canRepublish && republish ? "恢复并重新公开" : "恢复为私有草稿"}
        </Button>
      </div>
    </Modal>
  );
}
