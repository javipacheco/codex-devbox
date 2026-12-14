import {
  Check,
  CircleAlert,
  CircleMinus,
  LoaderCircle,
  Plug,
} from "lucide-react";
import type { McpToolEvent } from "./chatClient";
import { useI18n } from "./i18n";

export type McpActivityItem = Omit<McpToolEvent, "status"> & {
  status: McpToolEvent["status"] | "interrupted";
};

const statusDisplay = {
  in_progress: { label: "chat.mcpRunning", Icon: LoaderCircle },
  completed: { label: "chat.mcpCompleted", Icon: Check },
  failed: { label: "chat.mcpFailed", Icon: CircleAlert },
  interrupted: { label: "chat.mcpInterrupted", Icon: CircleMinus },
} as const;

export function ChatMcpActivity({ items }: { items: McpActivityItem[] }) {
  const { t } = useI18n();
  if (!items.length) return null;

  return (
    <section className="chat-mcp-activity" aria-label={t("chat.mcpActivity")}>
      <h2>
        <Plug size={15} aria-hidden="true" />
        {t("chat.mcpActivity")}
      </h2>
      <ul aria-live="polite">
        {items.map(({ id, server_name, tool, status }) => {
          const { Icon, label } = statusDisplay[status];
          return (
            <li key={id} data-mcp-status={status}>
              <Icon size={15} aria-hidden="true" />
              <span className="chat-mcp-call">
                <strong>{server_name}</strong>
                <code>{tool}</code>
              </span>
              <span className="chat-mcp-call-status">{t(label)}</span>
            </li>
          );
        })}
      </ul>
    </section>
  );
}
