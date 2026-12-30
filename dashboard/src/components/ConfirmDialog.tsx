import { type ReactNode, useEffect, useRef } from "react";

// The dashboard's own confirmation, before any action that changes the agent
// or a setting.
export function ConfirmDialog({
  title,
  children,
  confirmLabel,
  onConfirm,
  onCancel,
}: Readonly<{
  title: string;
  children: ReactNode;
  confirmLabel: string;
  onConfirm: () => void;
  onCancel: () => void;
}>) {
  const confirm = useRef<HTMLButtonElement>(null);
  // The dialog opens on a choice the handler just made, so the choice has focus.
  useEffect(() => {
    confirm.current?.focus();
  }, []);

  return (
    <div className="dialog-backdrop">
      <dialog
        open
        className="dialog"
        aria-modal="true"
        aria-labelledby="dialog-title"
        onKeyDown={(event) => {
          if (event.key === "Escape") onCancel();
        }}
      >
        <h2 id="dialog-title">{title}</h2>
        <div className="dialog-body">{children}</div>
        <div className="dialog-actions">
          <button type="button" className="secondary" onClick={onCancel}>
            Cancel
          </button>
          <button type="button" ref={confirm} onClick={onConfirm}>
            {confirmLabel}
          </button>
        </div>
      </dialog>
    </div>
  );
}
