import * as DialogPrimitive from "@radix-ui/react-dialog";
import * as TooltipPrimitive from "@radix-ui/react-tooltip";
import { Slot } from "@radix-ui/react-slot";
import { cva, type VariantProps } from "class-variance-authority";
import { clsx, type ClassValue } from "clsx";
import { twMerge } from "tailwind-merge";
import { AnimatePresence, motion } from "motion/react";
import { Check, Loader2, X, AlertCircle, Inbox } from "lucide-react";
import {
  useRef,
  useId,
  Children,
  isValidElement,
  cloneElement,
  useSyncExternalStore,
  type ReactElement,
  type Ref,
  type ButtonHTMLAttributes,
  type ReactNode,
  type HTMLAttributes,
} from "react";
import { useToasts } from "../../lib/store";
export const cn = (...inputs: ClassValue[]) => twMerge(clsx(inputs));
const buttonVariants = cva("button", {
  variants: {
    variant: {
      default: "button-primary",
      secondary: "button-secondary",
      ghost: "button-ghost",
      danger: "button-danger",
    },
    size: { default: "", sm: "button-sm", icon: "button-icon" },
  },
  defaultVariants: { variant: "default", size: "default" },
});
export function Button({
  className,
  variant,
  size,
  asChild,
  busy,
  children,
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> &
  VariantProps<typeof buttonVariants> & { asChild?: boolean; busy?: boolean }) {
  const Comp = asChild ? Slot : "button";
  return (
    <Comp
      className={cn(buttonVariants({ variant, size }), className)}
      {...props}
      type={props.type || "button"}
      disabled={busy || props.disabled}
    >
      {asChild ? (
        children
      ) : (
        <>
          {busy ? <Loader2 className="spin" size={16} /> : null}
          {children}
        </>
      )}
    </Comp>
  );
}
export function IconButton({
  label,
  children,
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & {
  label: string;
  ref?: Ref<HTMLButtonElement>;
}) {
  return (
    <Tooltip label={label}>
      <Button variant="ghost" size="icon" aria-label={label} {...props}>
        {children}
      </Button>
    </Tooltip>
  );
}
export function Tooltip({
  label,
  children,
}: {
  label: string;
  children: ReactNode;
}) {
  return (
    <TooltipPrimitive.Root delayDuration={400}>
      <TooltipPrimitive.Trigger asChild>{children}</TooltipPrimitive.Trigger>
      <TooltipPrimitive.Portal>
        <TooltipPrimitive.Content className="tooltip" sideOffset={8}>
          {label}
          <TooltipPrimitive.Arrow />
        </TooltipPrimitive.Content>
      </TooltipPrimitive.Portal>
    </TooltipPrimitive.Root>
  );
}
export function Modal({
  open,
  onOpenChange,
  title,
  description,
  children,
  wide = false,
}: {
  open: boolean;
  onOpenChange: (v: boolean) => void;
  title: string;
  description?: string;
  children: ReactNode;
  wide?: boolean;
}) {
  const contentRef = useRef<HTMLDivElement>(null);
  const opener = useRef<HTMLElement | null>(null);
  const wasOpen = useRef(false);
  // Capture before React mounts children with autoFocus. Capturing in Radix's
  // onOpenAutoFocus is too late: document.activeElement can already be inside.
  if (open && !wasOpen.current && typeof document !== "undefined") {
    const active = document.activeElement;
    opener.current =
      active instanceof HTMLElement && active !== document.body ? active : null;
  }
  wasOpen.current = open;
  return (
    <DialogPrimitive.Root open={open} onOpenChange={onOpenChange}>
      <AnimatePresence>
        {open && (
          <DialogPrimitive.Portal forceMount>
            <DialogPrimitive.Overlay asChild>
              <motion.div
                className="modal-overlay"
                initial={{ opacity: 0 }}
                animate={{ opacity: 1 }}
                exit={{ opacity: 0 }}
              />
            </DialogPrimitive.Overlay>
            <DialogPrimitive.Content
              asChild
              forceMount
              onOpenAutoFocus={(e) => {
                const field = contentRef.current?.querySelector<HTMLElement>(
                  "input:not([type=hidden]),textarea,[contenteditable=true]",
                );
                if (field) {
                  e.preventDefault();
                  field.focus();
                }
              }}
              onCloseAutoFocus={(e) => {
                const previous = opener.current;
                if (
                  previous?.isConnected &&
                  (document.activeElement === document.body ||
                    contentRef.current?.contains(document.activeElement))
                ) {
                  e.preventDefault();
                  previous.focus({ preventScroll: true });
                }
              }}
              onInteractOutside={(event) => {
                const target = event.detail.originalEvent.target;
                if (
                  target instanceof Element &&
                  target.closest(".toast-container")
                ) {
                  // Dismissing feedback must not also dismiss the current form.
                  event.preventDefault();
                }
              }}
              onEscapeKeyDown={(e) => {
                e.preventDefault();
                onOpenChange(false);
              }}
            >
              <motion.div
                ref={contentRef}
                className={cn("modal", wide && "modal-wide")}
                initial={{ opacity: 0, y: 16, scale: 0.98 }}
                animate={{ opacity: 1, y: 0, scale: 1 }}
                exit={{ opacity: 0, y: 8, scale: 0.98 }}
                transition={{ duration: 0.18 }}
              >
                <div className="modal-head">
                  <div>
                    <DialogPrimitive.Title>{title}</DialogPrimitive.Title>
                    <DialogPrimitive.Description
                      className={description ? "muted" : "sr-only"}
                    >
                      {description || title}
                    </DialogPrimitive.Description>
                  </div>
                  <DialogPrimitive.Close asChild>
                    <Button variant="ghost" size="icon" aria-label="关闭">
                      <X size={20} />
                    </Button>
                  </DialogPrimitive.Close>
                </div>
                {children}
              </motion.div>
            </DialogPrimitive.Content>
          </DialogPrimitive.Portal>
        )}
      </AnimatePresence>
    </DialogPrimitive.Root>
  );
}
export function Empty({
  title,
  description,
  action,
  icon,
}: {
  title: string;
  description?: string;
  action?: ReactNode;
  icon?: ReactNode;
}) {
  return (
    <div className="empty-state">
      <div className="empty-icon">{icon || <Inbox size={25} />}</div>
      <h3>{title}</h3>
      {description && <p>{description}</p>}
      {action}
    </div>
  );
}
export function Loading() {
  return (
    <div className="loading-content" role="status" aria-label="正在加载">
      <div className="skeleton skeleton-title" />
      <div className="skeleton" />
      <div className="skeleton" />
      <div className="skeleton" />
    </div>
  );
}
export function ErrorState({
  error,
  retry,
}: {
  error: unknown;
  retry?: () => void;
}) {
  return (
    <Empty
      icon={<AlertCircle />}
      title="暂时无法加载"
      description={error instanceof Error ? error.message : "请检查连接后再试"}
      action={retry && <Button onClick={retry}>重新加载</Button>}
    />
  );
}
export function Badge({
  children,
  tone = "neutral",
}: {
  children: ReactNode;
  tone?: string;
}) {
  return <span className={`badge badge-${tone}`}>{children}</span>;
}
export function tabPanel(group: string, value: string) {
  return {
    id: group + "-panel-" + value,
    role: "tabpanel",
    "aria-labelledby": group + "-tab-" + value,
  };
}
export function Tabs({
  items,
  value,
  group,
  onChange,
}: {
  items: { value: string; label: string; count?: number }[];
  group?: string;
  value: string;
  onChange: (v: string) => void;
}) {
  const tabsId = useId();
  return (
    <>
      <div className="tabs" role="tablist">
        {items.map((item) => (
          <button
            type="button"
            role="tab"
            id={group ? group + "-tab-" + item.value : undefined}
            aria-controls={group ? group + "-panel-" + item.value : undefined}
            tabIndex={value === item.value ? 0 : -1}
            aria-selected={value === item.value}
            key={item.value}
            className={cn("tab", value === item.value && "active")}
            onClick={() => onChange(item.value)}
            onKeyDown={(e) => {
              const index = items.findIndex((i) => i.value === item.value);
              const next =
                e.key === "ArrowRight"
                  ? (index + 1) % items.length
                  : e.key === "ArrowLeft"
                    ? (index - 1 + items.length) % items.length
                    : e.key === "Home"
                      ? 0
                      : e.key === "End"
                        ? items.length - 1
                        : -1;
              if (next >= 0) {
                e.preventDefault();
                onChange(items[next].value);
                (
                  e.currentTarget.parentElement?.querySelectorAll("button")[
                    next
                  ] as HTMLButtonElement
                )?.focus();
              }
            }}
          >
            {item.label}
            {item.count !== undefined && <span>{item.count}</span>}
            {value === item.value && (
              <motion.span
                className="tab-line"
                layoutId={`active-tab-${tabsId}`}
              />
            )}
          </button>
        ))}
      </div>
      {group &&
        items
          .filter((i) => i.value !== value)
          .map((i) => (
            <div key={i.value} hidden {...tabPanel(group, i.value)} />
          ))}
    </>
  );
}
export function Field({
  label,
  children,
  hint,
}: {
  label: string;
  children: ReactNode;
  hint?: string;
}) {
  const fieldId = useId();
  const labelId = `${fieldId}-label`;
  const hintId = `${fieldId}-hint`;
  const controls = Children.map(children, (child) => {
    if (!isValidElement(child)) return child;
    const element = child as ReactElement<Record<string, unknown>>;
    const nativeControl =
      typeof element.type === "string" &&
      ["input", "select", "textarea"].includes(element.type);
    const inputComponent =
      typeof element.type !== "string" && "onChange" in element.props;
    if (!nativeControl && !inputComponent) return child;
    const descriptions =
      [element.props["aria-describedby"], hint ? hintId : undefined]
        .filter(Boolean)
        .join(" ") || undefined;
    return cloneElement(element, {
      // A helper or validation message must not become part of a control's name.
      "aria-labelledby":
        element.props["aria-labelledby"] ||
        (element.props["aria-label"] ? undefined : labelId),
      "aria-describedby": descriptions,
    });
  });
  return (
    <label className="field">
      <span className="field-label" id={labelId}>
        {label}
      </span>
      {controls}
      {hint && <small id={hintId}>{hint}</small>}
    </label>
  );
}
function subscribeCompactToasts(listener: () => void) {
  const media = window.matchMedia("(max-width: 800px)");
  media.addEventListener("change", listener);
  return () => media.removeEventListener("change", listener);
}
export function Toasts() {
  const { items, remove } = useToasts();
  const compact = useSyncExternalStore(
    subscribeCompactToasts,
    () => window.matchMedia("(max-width: 800px)").matches,
    () => false,
  );
  const latestSuccess = items.filter((item) => !item.error).at(-1)?.id;
  // Saving, authorizing attachments and publishing can complete consecutively.
  // Keep the latest confirmation on small screens without hiding any error.
  const visible = compact
    ? items.filter((item) => item.error || item.id === latestSuccess)
    : items;
  return (
    <div className="toast-container" aria-live="polite">
      <AnimatePresence>
        {visible.map((t) => (
          <motion.div
            key={t.id}
            className={cn("toast", t.error && "toast-error")}
            role={t.error ? "alert" : "status"}
            initial={{ y: 20, opacity: 0, scale: 0.95 }}
            animate={{ y: 0, opacity: 1, scale: 1 }}
            exit={{ opacity: 0, x: 30 }}
          >
            {t.error ? <AlertCircle size={18} /> : <Check size={18} />}
            <span>{t.text}</span>
            <button aria-label="关闭通知" onClick={() => remove(t.id)}>
              <X size={15} />
            </button>
          </motion.div>
        ))}
      </AnimatePresence>
    </div>
  );
}
export function PageHead({
  eyebrow,
  title,
  description,
  actions,
}: {
  eyebrow?: string;
  title: string;
  description?: string;
  actions?: ReactNode;
}) {
  return (
    <header className="page-head">
      <div>
        {eyebrow && <div className="eyebrow">{eyebrow}</div>}
        <h1>{title}</h1>
        {description && <p>{description}</p>}
      </div>
      {actions && <div className="page-actions">{actions}</div>}
    </header>
  );
}

/** A panel owns its border; header/body explicitly own its internal spacing. */
export function PanelHeader({
  title,
  description,
  actions,
  className,
}: {
  title: ReactNode;
  description?: ReactNode;
  actions?: ReactNode;
  className?: string;
}) {
  return (
    <header className={cn("panel-head", "panel-header", className)}>
      <div>
        <h2>{title}</h2>
        {description && <p className="muted">{description}</p>}
      </div>
      {actions && <div className="panel-actions">{actions}</div>}
    </header>
  );
}
export function PanelBody({
  className,
  ...props
}: HTMLAttributes<HTMLDivElement>) {
  return <div className={cn("panel-body", className)} {...props} />;
}
export function ContentContainer({
  reading = false,
  className,
  ...props
}: HTMLAttributes<HTMLDivElement> & { reading?: boolean }) {
  return (
    <div
      className={cn(
        "content-container",
        reading && "content-container-reading",
        className,
      )}
      {...props}
    />
  );
}
export function SectionTitle({
  children,
  as: Heading = "h2",
}: {
  children: ReactNode;
  as?: "h2" | "h3";
}) {
  return <Heading className="section-title">{children}</Heading>;
}
export function ActionToolbar({
  className,
  ...props
}: HTMLAttributes<HTMLDivElement>) {
  return <div className={cn("action-toolbar", className)} {...props} />;
}
// Existing names remain the canonical implementation; new pages use the same
// states and form semantics rather than a second visual/component system.
export {
  PageHead as PageHeader,
  Field as FormField,
  Empty as EmptyState,
  Loading as LoadingState,
};
