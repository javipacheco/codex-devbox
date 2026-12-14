import { useI18n } from "./i18n";
import { useEffect, useState } from "react";
import { CheckCircle2, CircleAlert, LoaderCircle, X } from "lucide-react";

type Kind = "success" | "error" | "loading";
type Props = {
  message: string;
  kind: Kind;
  notificationId?: number;
  dismiss?: () => void;
};
type Content = Pick<Props, "message" | "kind" | "notificationId" | "dismiss">;

export function Toast({ message, kind, notificationId, dismiss }: Props) {
  const { t } = useI18n();
  const [content, setContent] = useState<Content | null>(null);
  const [phase, setPhase] = useState("visible");
  useEffect(() => {
    const reduced = window.matchMedia(
      "(prefers-reduced-motion: reduce)",
    ).matches;
    if (message) {
      setContent({ message, kind, notificationId, dismiss });
      setPhase(reduced ? "visible" : "entering");
      if (reduced) return;
      const timer = window.setTimeout(() => setPhase("visible"), 340);
      return () => window.clearTimeout(timer);
    }
    if (!content) return;
    if (reduced) {
      setContent(null);
      return;
    }
    setPhase("exiting");
    const timer = window.setTimeout(() => setContent(null), 300);
    return () => window.clearTimeout(timer);
    // Keep the last content mounted until its exit finishes.
  }, [message, kind, notificationId]);
  if (!content) return null;
  const Icon =
    content.kind === "success"
      ? CheckCircle2
      : content.kind === "error"
        ? CircleAlert
        : LoaderCircle;
  return (
    <div
      key={`${content.kind}:${content.notificationId ?? content.message}`}
      className={`toast toast--${content.kind} toast--${phase}`}
      data-state={phase}
      onAnimationEnd={(event) => {
        if (event.target !== event.currentTarget) return;
        if (phase === "exiting" && event.animationName === "toast-exit")
          setContent(null);
        if (phase === "entering" && event.animationName === "toast-enter")
          setPhase("visible");
      }}
      role={content.kind === "error" ? "alert" : "status"}
      aria-atomic="true"
      aria-hidden={!message || phase === "exiting"}
    >
      <Icon className="toast-icon" size={19} aria-hidden="true" />
      <p>{content.message}</p>
      {content.dismiss && (
        <button
          type="button"
          className="toast-close"
          disabled={phase === "exiting"}
          aria-label={
            content.kind === "error"
              ? t("common.closeError")
              : t("common.closeNotice")
          }
          onClick={content.dismiss}
        >
          <X size={16} aria-hidden="true" />
        </button>
      )}
    </div>
  );
}
