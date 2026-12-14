import { ChevronRight, Pencil, Plug, Plus, Trash2 } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { ClientError, errorMessage } from "./errors";
import { useI18n } from "./i18n";
import {
  listMcps,
  manageMcps,
  type Mcp,
  type ManagedMcp,
  type McpTools,
} from "./mcpClient";
import "./mcps.css";

type Editor = {
  id?: string;
  url: string;
  name: string;
  available: string[];
  tools: string[];
};

export function Mcps({ base, active }: { base: string; active: boolean }) {
  const { t, number } = useI18n();
  const key = useRef("");
  const [unlocking, setUnlocking] = useState(false);
  const [unlocked, setUnlocked] = useState(false);
  const [servers, setServers] = useState<Mcp[] | null>(null);
  const [managed, setManaged] = useState<ManagedMcp[]>([]);
  const [editor, setEditor] = useState<Editor | null>(null);
  const [busy, setBusy] = useState(false);
  const [catalogError, setCatalogError] = useState<unknown>(null);
  const [error, setError] = useState<unknown>(null);

  useEffect(() => {
    if (!active || !base) return;
    const controller = new AbortController();
    listMcps(base, controller.signal)
      .then((result) => {
        if (controller.signal.aborted) return;
        setServers(result);
        setCatalogError(null);
      })
      .catch((cause) => {
        if (!controller.signal.aborted) setCatalogError(cause);
      });
    return () => controller.abort();
  }, [active, base]);

  function lock() {
    key.current = "";
    setUnlocked(false);
    setUnlocking(false);
    setManaged([]);
    setEditor(null);
  }

  async function run(work: () => Promise<void>) {
    setBusy(true);
    setError(null);
    try {
      await work();
    } catch (cause) {
      if (cause instanceof ClientError && cause.key === "mcp.invalidKey") {
        lock();
        setUnlocking(true);
      }
      setError(cause);
    } finally {
      setBusy(false);
    }
  }

  async function unlock(candidate: string) {
    const { servers } = await manageMcps(base, candidate, "/admin");
    key.current = candidate;
    sync(servers);
    setUnlocked(true);
    setUnlocking(false);
  }

  function sync(result: ManagedMcp[]) {
    setManaged(result);
    setCatalogError(null);
    setServers(result.map(({ id, name }) => ({ id, name })));
  }

  async function probe(current: Editor) {
    const result: McpTools = await manageMcps(
      base,
      key.current,
      "/probe",
      "POST",
      {
        url: current.url,
      },
    );
    setEditor({
      ...current,
      name: current.name || result.name,
      tools: current.tools.filter((name) => result.tools.includes(name)),
      available: result.tools,
    });
  }

  async function save(current: Editor) {
    const body = { name: current.name, tools: current.tools, url: current.url };
    const saved: ManagedMcp = await manageMcps(
      base,
      key.current,
      current.id ? `/${current.id}` : "",
      current.id ? "PUT" : "POST",
      body,
    );
    sync([...managed.filter(({ id }) => id !== saved.id), saved]);
    setEditor(null);
  }

  async function remove(server: ManagedMcp) {
    if (!window.confirm(t("mcp.confirmDelete", { name: server.name }))) return;
    await manageMcps(base, key.current, `/${server.id}`, "DELETE");
    sync(managed.filter(({ id }) => id !== server.id));
  }

  const entries: (Mcp | ManagedMcp)[] = unlocked ? managed : (servers ?? []);

  return (
    <section className="mcp-page">
      <div className="page-heading">
        <h1>{t("nav.mcps")}</h1>
        <div className="actions">
          {unlocked ? (
            <>
              <button disabled={busy} onClick={lock}>
                {t("mcp.lock")}
              </button>
              <button
                className="primary"
                disabled={busy}
                onClick={() =>
                  setEditor({ url: "", name: "", tools: [], available: [] })
                }
              >
                <Plus size={16} aria-hidden="true" />
                {t("mcp.add")}
              </button>
            </>
          ) : (
            !unlocking && (
              <button disabled={!base} onClick={() => setUnlocking(true)}>
                {t("mcp.manage")}
              </button>
            )
          )}
        </div>
      </div>
      {!!error && (
        <p role="alert" className="chat-error">
          {errorMessage(error, t)}
        </p>
      )}
      {unlocking && (
        <form
          className="mcp-card"
          onSubmit={(event) => {
            event.preventDefault();
            const candidate = new FormData(event.currentTarget).get(
              "admin-key",
            );
            event.currentTarget.reset();
            if (typeof candidate === "string" && candidate)
              void run(() => unlock(candidate));
          }}
        >
          <label>
            {t("mcp.key")}
            <input
              type="password"
              name="admin-key"
              autoComplete="off"
              required
            />
          </label>
          <div className="actions">
            <button
              type="button"
              disabled={busy}
              onClick={() => setUnlocking(false)}
            >
              {t("common.cancel")}
            </button>
            <button className="primary" disabled={busy}>
              {t("mcp.unlock")}
            </button>
          </div>
        </form>
      )}
      {editor && (
        <form
          className="mcp-card"
          onSubmit={(event) => {
            event.preventDefault();
            if (editor.tools.length) void run(() => save(editor));
          }}
        >
          <h2>{t(editor.id ? "mcp.edit" : "mcp.addUrl")}</h2>
          <label>
            {t("mcp.url")}
            <input
              type="url"
              required
              maxLength={2048}
              disabled={busy}
              value={editor.url}
              onChange={(event) =>
                setEditor({
                  ...editor,
                  url: event.target.value,
                  available: [],
                  tools: [],
                })
              }
            />
          </label>
          <button
            type="button"
            disabled={busy || !editor.url}
            onClick={() => void run(() => probe(editor))}
          >
            {t("mcp.connect")}
          </button>
          {editor.available.length > 0 && (
            <>
              <label>
                {t("common.name")}
                <input
                  required
                  maxLength={128}
                  value={editor.name}
                  disabled={busy}
                  onChange={(event) =>
                    setEditor({ ...editor, name: event.target.value })
                  }
                />
              </label>
              <fieldset disabled={busy}>
                <legend>{t("mcp.tools")}</legend>
                {editor.available.map((tool) => (
                  <label key={tool} className="mcp-option">
                    <input
                      type="checkbox"
                      checked={editor.tools.includes(tool)}
                      onChange={(event) =>
                        setEditor({
                          ...editor,
                          tools: event.target.checked
                            ? [...editor.tools, tool]
                            : editor.tools.filter((name) => name !== tool),
                        })
                      }
                    />
                    <code>{tool}</code>
                  </label>
                ))}
              </fieldset>
            </>
          )}
          <div className="actions">
            <button
              type="button"
              disabled={busy}
              onClick={() => setEditor(null)}
            >
              {t("common.cancel")}
            </button>
            <button
              className="primary"
              disabled={busy || !editor.name.trim() || !editor.tools.length}
            >
              {t("common.save")}
            </button>
          </div>
        </form>
      )}
      {!!catalogError && (
        <p role="alert" className="chat-error">
          {errorMessage(catalogError, t)}
        </p>
      )}
      {base && !catalogError && servers === null && (
        <p role="status">{t("common.processing")}</p>
      )}
      {!catalogError && servers?.length === 0 && <p>{t("mcp.empty")}</p>}
      {entries.length > 0 && (
        <ul className="mcp-list">
          {entries.map((server) => (
            <li className="mcp-entry" key={server.id}>
              <span className="mcp-entry-icon">
                <Plug size={18} aria-hidden="true" />
              </span>
              <div className="mcp-entry-main">
                <h2>{server.name}</h2>
                {"url" in server && (
                  <p className="mcp-entry-url">{server.url}</p>
                )}
                <div className="mcp-entry-meta">
                  {"tools" in server && (
                    <span>
                      {t(
                        server.tools.length === 1
                          ? "mcp.toolCountOne"
                          : "mcp.toolCount",
                        {
                          count: number(server.tools.length),
                        },
                      )}
                    </span>
                  )}
                  <details className="mcp-entry-id">
                    <summary>
                      <ChevronRight size={12} aria-hidden="true" />
                      {t("mcp.apiId")}
                    </summary>
                    <code>{server.id}</code>
                  </details>
                </div>
              </div>
              {"url" in server && (
                <div className="mcp-entry-actions">
                  <button
                    type="button"
                    disabled={busy}
                    aria-label={t("mcp.edit")}
                    title={t("mcp.edit")}
                    onClick={() =>
                      setEditor({ ...server, available: server.tools })
                    }
                  >
                    <Pencil size={15} aria-hidden="true" />
                  </button>
                  <button
                    type="button"
                    className="mcp-entry-delete"
                    disabled={busy}
                    aria-label={t("mcp.delete")}
                    title={t("mcp.delete")}
                    onClick={() => void run(() => remove(server))}
                  >
                    <Trash2 size={15} aria-hidden="true" />
                  </button>
                </div>
              )}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
