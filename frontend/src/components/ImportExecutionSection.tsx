import { useState, type ReactNode } from "react";

/** Polling may change the default, but must not close records the owner opened. */
export function ImportExecutionSection({
  defaultOpen,
  children,
}: {
  defaultOpen: boolean;
  children: ReactNode;
}) {
  const [ownerOpen, setOwnerOpen] = useState<boolean | null>(null);
  const open = ownerOpen ?? defaultOpen;
  return (
    <details className="import-execution" open={open}>
      <summary
        onClick={(event) => {
          event.preventDefault();
          setOwnerOpen(!open);
        }}
      >
        识别进度与任务记录
      </summary>
      {children}
    </details>
  );
}
