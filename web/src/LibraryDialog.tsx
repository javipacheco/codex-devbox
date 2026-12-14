import { useI18n } from "./i18n";
import { useEffect, useRef } from "react";
import { Toast } from "./Toast";
export type DialogState = {
  kind:
    | "project"
    | "rename-project"
    | "rename-prompt"
    | "delete-project"
    | "delete-prompt";
  value: string;
};
type Props = {
  dialog: DialogState;
  busy: boolean;
  error: string;
  clearError: () => void;
  close: () => void;
  setValue: (value: string) => void;
  submit: () => void;
};
export function LibraryDialog({
  dialog,
  busy,
  error,
  clearError,
  close,
  setValue,
  submit,
}: Props) {
  const { t } = useI18n();
  const element = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const previous = document.activeElement;
    const modal = element.current!;
    modal.showModal();
    return () => {
      modal.close();
      if (previous instanceof HTMLElement && previous.isConnected)
        previous.focus();
      else document.getElementById("main")?.focus();
    };
  }, []);
  return (
    <div className="modal-backdrop">
      <dialog
        ref={element}
        onCancel={(e) => {
          e.preventDefault();
          if (!busy) close();
        }}
        aria-labelledby="dialog-title"
      >
        <form
          onSubmit={(e) => {
            e.preventDefault();
            submit();
          }}
        >
          <h2 id="dialog-title">
            {dialog.kind.startsWith("delete")
              ? t("dialog.deleteTitle")
              : dialog.kind === "project"
                ? t("project.new")
                : dialog.kind === "rename-project"
                  ? t("project.rename")
                  : t("prompt.rename")}
          </h2>
          {dialog.kind.startsWith("delete") ? (
            <p>
              {t(
                dialog.kind === "delete-project"
                  ? "dialog.deleteProject"
                  : "dialog.deletePrompt",
                { name: dialog.value },
              )}
            </p>
          ) : (
            <>
              <label htmlFor="dialog-name">{t("common.name")}</label>
              <input
                id="dialog-name"
                disabled={busy}
                required
                maxLength={128}
                value={dialog.value}
                onChange={(e) => setValue(e.target.value)}
              />
            </>
          )}
          <div className="actions">
            <button type="button" disabled={busy} onClick={() => close()}>
              {t("common.cancel")}
            </button>
            <button
              className={
                dialog.kind.startsWith("delete") ? "danger" : "primary"
              }
              disabled={busy || !dialog.value.trim()}
            >
              {dialog.kind.startsWith("delete")
                ? t("dialog.deleteConfirm")
                : t("common.save")}
            </button>
          </div>
          <div className="toast-region">
            <Toast
              message={error || (busy ? t("common.processing") : "")}
              kind={error ? "error" : "loading"}
              dismiss={error ? clearError : undefined}
            />
          </div>
        </form>
      </dialog>
    </div>
  );
}
