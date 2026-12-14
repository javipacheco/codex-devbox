import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
} from "react";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import {
  ArrowUp,
  ChevronDown,
  History,
  MessageSquare,
  Plus,
  Square,
} from "lucide-react";
import {
  conversation,
  history,
  modelIds,
  streamTurn,
  type ConversationDetail,
  type HistoryPage,
  type McpToolEvent,
  type Turn,
} from "./chatClient";
import { ChatPrompt, type PromptSelection } from "./ChatPrompt";
import { ChatMcpActivity, type McpActivityItem } from "./ChatMcpActivity";
import type { Project } from "./client";
import { ClientError, errorMessage } from "./errors";
import { useI18n, type MessageKey } from "./i18n";
import { listMcps, loadChatMcps, saveChatMcps, type Mcp } from "./mcpClient";
import "./chat.css";

type PendingTurn = {
  id: string;
  previousCount: number;
  text: string;
  draftMcpIds?: string[];
};
type Preview = { user: string; assistant: string };
const EMPTY_HISTORY: HistoryPage = {
  data: [],
  limit: 20,
  offset: 0,
  has_more: false,
};

export function Chat({
  base,
  projects,
  active,
}: {
  base: string;
  projects: Project[];
  active: boolean;
}) {
  const { t, language, number } = useI18n();
  const [page, setPage] = useState(EMPTY_HISTORY);
  const [historyOpen, setHistoryOpen] = useState(true);
  const [historyLoading, setHistoryLoading] = useState(false);
  const [historyError, setHistoryError] = useState<unknown>(null);
  const [catalog, setCatalog] = useState({
    ids: ["codex"],
    unavailable: false,
  });
  const [detail, setDetail] = useState<ConversationDetail | null>(null);
  const [opening, setOpening] = useState(false);
  const [sending, setSending] = useState(false);
  const [draft, setDraft] = useState("");
  const [model, setModel] = useState("codex");
  const [mcps, setMcps] = useState<Mcp[] | null>(null);
  const [selectedMcpIds, setMcpIds] = useState<string[]>([]);
  const [selection, selectPrompt] = useState<PromptSelection | null>(null);
  const [newChatKey, setNewChatKey] = useState(0);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [mcpActivity, setMcpActivity] = useState<McpActivityItem[]>([]);
  const [uncertain, setUncertain] = useState<PendingTurn | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [announcement, setAnnouncement] = useState<MessageKey | null>(null);
  const generation = useRef<AbortController | null>(null);
  const alive = useRef(true);
  const historyRequest = useRef(0);
  const scroll = useRef<HTMLDivElement>(null);
  const follow = useRef(true);
  const modelId = catalog.ids.includes(model) ? model : "codex";
  const busy = opening || sending;
  const mcpIds =
    mcps === null
      ? selectedMcpIds
      : selectedMcpIds.filter((id) => mcps.some((server) => server.id === id));

  const refreshHistory = useCallback(
    async (offset = 0, signal?: AbortSignal) => {
      if (!base) return;
      const request = ++historyRequest.current;
      setHistoryLoading(true);
      setHistoryError(null);
      try {
        const next = await history(base, offset, signal);
        if (request === historyRequest.current && !signal?.aborted) {
          setPage((old) => ({
            ...next,
            data: offset
              ? [
                  ...new Map(
                    [...old.data, ...next.data].map((item) => [item.id, item]),
                  ).values(),
                ]
              : next.data,
          }));
        }
      } catch (error) {
        if (request === historyRequest.current && !signal?.aborted)
          setHistoryError(error);
      } finally {
        if (request === historyRequest.current && !signal?.aborted)
          setHistoryLoading(false);
      }
    },
    [base],
  );

  useEffect(() => {
    alive.current = true;
    const controller = new AbortController();
    if (base) {
      void refreshHistory(0, controller.signal);
      modelIds(base, controller.signal)
        .then((ids) => {
          if (!controller.signal.aborted)
            setCatalog({ ids, unavailable: false });
        })
        .catch(() => {
          if (!controller.signal.aborted)
            setCatalog({ ids: ["codex"], unavailable: true });
        });
    }
    return () => {
      alive.current = false;
      ++historyRequest.current;
      controller.abort();
      generation.current?.abort();
    };
  }, [base, refreshHistory]);

  useEffect(() => {
    if (!active || !base) return;
    const controller = new AbortController();
    listMcps(base, controller.signal)
      .then((servers) => {
        if (controller.signal.aborted) return;
        setMcps(servers);
      })
      .catch(() => {});
    return () => controller.abort();
  }, [active, base]);

  useLayoutEffect(() => {
    if (follow.current && scroll.current)
      scroll.current.scrollTop = scroll.current.scrollHeight;
  }, [active, detail, preview, mcpActivity]);

  function resetComposer() {
    setDraft("");
    setMcpActivity([]);
    setMcpIds([]);
    selectPrompt(null);
    setUncertain(null);
    setError(null);
    setAnnouncement(null);
    follow.current = true;
  }

  function newChat() {
    resetComposer();
    setDetail(null);
    setModel("codex");
    setNewChatKey((key) => key + 1);
  }

  async function open(id: string) {
    setOpening(true);
    setError(null);
    try {
      const latest = await conversation(base, id);
      if (!alive.current) return;
      resetComposer();
      setDetail(latest);
      setMcpIds(loadChatMcps(base, latest.id));
      setModel(latest.model);
    } catch (error) {
      if (alive.current) setError(error);
    } finally {
      if (alive.current) setOpening(false);
    }
  }

  async function checkTurn(pending: PendingTurn): Promise<boolean> {
    const latest = await conversation(base, pending.id);
    const added = latest.messages.slice(pending.previousCount);
    const confirmed = added.some(
      (message, index) =>
        message.role === "user" &&
        message.content === pending.text &&
        added[index + 1]?.role === "assistant",
    );
    if (alive.current) {
      setDetail(
        latest.messages.length || pending.previousCount ? latest : null,
      );
      if (confirmed) {
        setDraft("");
        setPreview(null);
        selectPrompt(null);
        if (pending.draftMcpIds)
          saveChatMcps(base, pending.id, pending.draftMcpIds);
      }
      setUncertain(null);
    }
    return confirmed;
  }

  async function verifyTurn() {
    if (!uncertain) return;
    setOpening(true);
    try {
      const confirmed = await checkTurn(uncertain);
      if (!alive.current) return;
      setError(null);
      setAnnouncement(confirmed ? "chat.completed" : "chat.notSaved");
      void refreshHistory();
    } catch (error) {
      if (alive.current) setError(error);
    } finally {
      if (alive.current) setOpening(false);
    }
  }

  const parametersReady =
    !selection ||
    Boolean(
      selection.version?.parameters.every(
        (name) =>
          Object.hasOwn(selection.values, name) &&
          selection.values[name].trim(),
      ),
    );
  const canSend = Boolean(
    base && draft.trim() && parametersReady && !busy && !uncertain,
  );

  function showMcpEvent(event: McpToolEvent) {
    setMcpActivity((items) => {
      const current = items.find((item) => item.id === event.id);
      if (!current) return [...items, event];
      if (current.status !== "in_progress" || event.status === "in_progress")
        return items;
      return items.map((item) => (item.id === event.id ? event : item));
    });
  }

  async function send() {
    if (!canSend || generation.current) return;
    const controller = new AbortController();
    generation.current = controller;
    const text = draft;
    const previousCount = detail?.messages.length ?? 0;
    let id = detail?.id;
    let answer = "";
    let resolvedModel = modelId;
    let completed = false;
    const turn: Turn = {
      model: modelId,
      messages: [{ role: "user", content: text }],
      ...(mcpIds.length ? { mcp_ids: mcpIds } : {}),
    };
    if (id) {
      turn.conversation_id = id;
    } else if (selection?.version) {
      turn.prompt_id = selection.id;
      if (selection.version.parameters.length) {
        turn.prompt_parameters = Object.fromEntries(
          selection.version.parameters.map((name) => [
            name,
            selection.values[name],
          ]),
        );
      }
    }
    setError(null);
    setAnnouncement(null);
    follow.current = true;
    setSending(true);
    setMcpActivity([]);
    setPreview({ user: text, assistant: "" });
    try {
      await streamTurn(base, turn, controller.signal, (frame) => {
        id ??= frame.conversation_id;
        resolvedModel = frame.model ?? resolvedModel;
        const tool = frame.codex_event?.item;
        if (alive.current && tool?.type === "mcp_tool_call") showMcpEvent(tool);
        const delta = frame.choices?.[0]?.delta?.content;
        if (typeof delta === "string" && alive.current) {
          answer += delta;
          setPreview({ user: text, assistant: answer });
        }
      });
      if (!alive.current) return;
      if (!id) throw new ClientError("chat.streamInterrupted");
      completed = true;
      const timestamp = Math.floor(Date.now() / 1000);
      setDetail({
        id,
        model: resolvedModel,
        title: detail?.title ?? text.replace(/\s+/g, " ").trim().slice(0, 80),
        updated: timestamp,
        last_turn_incomplete: false,
        messages: [
          ...(detail?.messages ?? []),
          { role: "user", content: text, created: timestamp },
          { role: "assistant", content: answer, created: timestamp },
        ],
      });
      setDraft("");
      setPreview(null);
      selectPrompt(null);
      if (!detail) saveChatMcps(base, id, mcpIds);
      setAnnouncement("chat.completed");
      const latest = await conversation(base, id);
      if (alive.current) setDetail(latest);
    } catch (error) {
      if (!alive.current) return;
      if (completed) return;
      if (id) {
        const pending = {
          id,
          previousCount,
          text,
          draftMcpIds: detail ? undefined : mcpIds,
        };
        try {
          if (await checkTurn(pending)) {
            if (alive.current) setAnnouncement("chat.completed");
            return;
          }
        } catch {
          if (alive.current) setUncertain(pending);
        }
      }
      if (!alive.current) return;
      if (controller.signal.aborted) {
        setAnnouncement("chat.stopped");
      } else {
        setError(error);
      }
    } finally {
      generation.current = null;
      if (alive.current) {
        setMcpActivity((items) =>
          items.map((item) =>
            item.status === "in_progress"
              ? { ...item, status: "interrupted" }
              : item,
          ),
        );
        setPreview(null);
        setSending(false);
        void refreshHistory();
      }
    }
  }

  const visible = detail?.messages.filter(
    ({ role }) => role === "user" || role === "assistant",
  );
  const date = new Intl.DateTimeFormat(language, { dateStyle: "medium" });
  return (
    <div className="chat-page">
      <header className="chat-heading">
        <h1>{t("nav.chat")}</h1>
        <button
          type="button"
          className="primary"
          onClick={newChat}
          disabled={busy || !base}
        >
          <Plus size={17} aria-hidden="true" /> {t("chat.new")}
        </button>
      </header>
      <div className="chat-layout">
        <aside className="chat-history" aria-labelledby="chat-history-label">
          <h2 id="chat-history-label">
            <button
              type="button"
              aria-expanded={historyOpen}
              aria-controls="chat-history-list"
              onClick={() => setHistoryOpen(!historyOpen)}
            >
              <History size={17} aria-hidden="true" />
              {t("chat.history")}
              <ChevronDown size={16} aria-hidden="true" />
            </button>
          </h2>
          <div
            id="chat-history-list"
            className="chat-history-list"
            hidden={!historyOpen}
          >
            {page.data.map((item) => (
              <button
                type="button"
                key={item.id}
                disabled={busy}
                aria-current={detail?.id === item.id ? "true" : undefined}
                onClick={() => void open(item.id)}
              >
                <span>{item.title || t("chat.untitled")}</span>
                <time dateTime={new Date(item.updated * 1000).toISOString()}>
                  {date.format(item.updated * 1000)}
                </time>
              </button>
            ))}
            {base && !page.data.length && !historyLoading && !historyError && (
              <p>{t("chat.noHistory")}</p>
            )}
            {!!historyError && (
              <div>
                <p className="chat-error" role="alert">
                  {errorMessage(historyError, t)}
                </p>
                <button type="button" onClick={() => void refreshHistory()}>
                  {t("chat.reloadHistory")}
                </button>
              </div>
            )}
            {page.has_more && (
              <button
                type="button"
                className="chat-more"
                disabled={historyLoading || busy}
                onClick={() => void refreshHistory(page.offset + page.limit)}
              >
                {t("chat.more")}
              </button>
            )}
            {historyLoading && <p role="status">{t("chat.loadingHistory")}</p>}
          </div>
        </aside>

        <section className="chat-thread" aria-label={t("chat.thread")}>
          <div
            className="chat-scroll"
            ref={scroll}
            onScroll={(event) => {
              const panel = event.currentTarget;
              follow.current =
                panel.scrollHeight - panel.clientHeight - panel.scrollTop < 80;
            }}
          >
            <div className="chat-messages">
              {!visible?.length && !preview && (
                <div className="chat-empty">
                  <span className="chat-empty-icon">
                    <MessageSquare size={25} aria-hidden="true" />
                  </span>
                  <h2>{t("chat.emptyTitle")}</h2>
                  <p>{t(base ? "chat.emptyHint" : "chat.configure")}</p>
                </div>
              )}
              {visible?.map((message, index) => (
                <ChatMessage
                  key={index}
                  role={message.role}
                  content={message.content}
                />
              ))}
              {preview && <ChatMessage role="user" content={preview.user} />}
              <ChatMcpActivity items={mcpActivity} />
              {preview && (
                <ChatMessage
                  role="assistant"
                  content={preview.assistant || t("chat.generating")}
                />
              )}
            </div>
          </div>

          <form
            className="chat-composer"
            onSubmit={(event) => {
              event.preventDefault();
              void send();
            }}
          >
            {detail?.last_turn_incomplete && !preview && (
              <p className="chat-status">{t("chat.incomplete")}</p>
            )}
            {!!error && (
              <p className="chat-error" role="alert">
                {errorMessage(error, t)}
              </p>
            )}
            {uncertain && (
              <div className="chat-verify" role="status">
                <p>{t("chat.uncertain")}</p>
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void verifyTurn()}
                >
                  {t("chat.verify")}
                </button>
              </div>
            )}
            <div className="chat-controls">
              <label className="chat-model">
                {t("chat.model")}
                <select
                  value={modelId}
                  onChange={(event) => setModel(event.target.value)}
                  disabled={busy || !base}
                >
                  {catalog.ids.map((id) => (
                    <option key={id} value={id}>
                      {id === "codex" ? t("chat.defaultModel") : id}
                    </option>
                  ))}
                </select>
              </label>
              {!detail && (
                <ChatPrompt
                  key={newChatKey}
                  base={base}
                  projects={projects}
                  selection={selection}
                  select={selectPrompt}
                  disabled={busy || !base}
                />
              )}
            </div>
            {mcps && mcps.length > 0 && (
              <details className="chat-mcps">
                <summary>
                  {t("mcp.chatSelection", { count: number(mcpIds.length) })}
                </summary>
                {mcps.map((server) => (
                  <label key={server.id} className="mcp-option">
                    <input
                      type="checkbox"
                      checked={mcpIds.includes(server.id)}
                      disabled={
                        busy ||
                        !!uncertain ||
                        (mcpIds.length >= 8 && !mcpIds.includes(server.id))
                      }
                      onChange={(event) => {
                        const next = event.target.checked
                          ? [...mcpIds, server.id]
                          : mcpIds.filter((id) => id !== server.id);
                        setMcpIds(next);
                        if (detail) saveChatMcps(base, detail.id, next);
                      }}
                    />
                    {server.name}
                  </label>
                ))}
              </details>
            )}
            {catalog.unavailable && (
              <p className="chat-status">{t("chat.catalogUnavailable")}</p>
            )}
            <div className="chat-input">
              <textarea
                aria-label={t("chat.message")}
                placeholder={t("chat.message")}
                value={draft}
                rows={2}
                maxLength={16384}
                disabled={busy || !base}
                onChange={(event) => setDraft(event.target.value)}
                onKeyDown={(event) => {
                  if (
                    event.key === "Enter" &&
                    !event.shiftKey &&
                    !event.nativeEvent.isComposing
                  ) {
                    event.preventDefault();
                    if (canSend) event.currentTarget.form?.requestSubmit();
                  }
                }}
              />
              {preview ? (
                <button
                  type="button"
                  className="chat-send"
                  aria-label={t("chat.stop")}
                  title={t("chat.stop")}
                  onClick={() => generation.current?.abort()}
                >
                  <Square size={17} aria-hidden="true" />
                </button>
              ) : (
                <button
                  type="submit"
                  className="primary chat-send"
                  disabled={!canSend}
                  aria-label={t("chat.send")}
                  title={t("chat.send")}
                >
                  <ArrowUp size={21} aria-hidden="true" />
                </button>
              )}
            </div>
            {announcement && (
              <p className="chat-status" role="status">
                {t(announcement)}
              </p>
            )}
          </form>
        </section>
      </div>
    </div>
  );
}

function ChatMessage({ role, content }: { role: string; content: string }) {
  const { t } = useI18n();
  return (
    <article
      className={`chat-message chat-message-${role}`}
      aria-label={t(role === "user" ? "chat.you" : "chat.assistant")}
    >
      <div className="chat-message-label">
        {t(role === "user" ? "chat.you" : "chat.assistant")}
      </div>
      {role === "user" ? (
        <div className="chat-user-text">{content}</div>
      ) : (
        <div className="chat-markdown">
          <Markdown
            remarkPlugins={[remarkGfm]}
            skipHtml
            disallowedElements={["img"]}
            components={{
              table: ({ children }) => (
                <div
                  className="chat-table-scroll"
                  role="region"
                  aria-label={t("chat.markdownTable")}
                  tabIndex={0}
                >
                  <table>{children}</table>
                </div>
              ),
            }}
          >
            {content}
          </Markdown>
        </div>
      )}
    </article>
  );
}
