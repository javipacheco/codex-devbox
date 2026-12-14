import { useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import Markdown from "react-markdown";
import {
  Layers,
  Plus,
  Search,
  ChevronRight,
  Copy,
  Trash2,
  Pencil,
  Check,
  Code2,
  Eye,
  PanelLeftClose,
  Folder,
} from "lucide-react";
import "./styles.css";
import {
  normalize,
  loadProjects,
  request,
  type Project,
  type Prompt,
  type Version,
} from "./client";
import { Sidebar, type Section } from "./Sidebar";
import { Chat } from "./Chat";
import { Mcps } from "./Mcps";
import { Preferences } from "./Preferences";
import { LibraryDialog, type DialogState } from "./LibraryDialog";
import { Toast } from "./Toast";
import {
  I18nProvider,
  useI18n,
  type MessageKey,
  type Params,
  type Message,
} from "./i18n";
import { ClientError, errorMessage } from "./errors";
function App() {
  const { t, language, number: n } = useI18n();
  const [base, setBase] = useState(""),
    [url, setUrl] = useState(""),
    [section, setSection] = useState<Section>("chat"),
    [theme, setTheme] = useState(
      localStorage.getItem("devbox-theme") || "system",
    );
  const [projects, setProjects] = useState<Project[]>([]),
    [project, setProject] = useState<(Project & { prompts: Prompt[] }) | null>(
      null,
    ),
    [prompt, setPrompt] = useState<Prompt | null>(null),
    [version, setVersion] = useState<Version | null>(null),
    [active, setActive] = useState<Version | null>(null);
  const [draft, setDraft] = useState(""),
    [creating, setCreating] = useState(false),
    [name, setName] = useState(""),
    [search, setSearch] = useState(""),
    [preview, setPreview] = useState(false),
    [busy, setBusy] = useState(false),
    [error, setError] = useState<unknown>(null),
    [notice, setNotice] = useState<(Message & { id: number }) | null>(null);
  const [dialog, setDialog] = useState<DialogState | null>(null);
  const [mcpsVisited, setMcpsVisited] = useState(false);
  const dirty = creating
    ? Boolean(name || draft)
    : draft !== (version?.markdown || "");
  const guard = () => !dirty || window.confirm(t("dialog.unsaved"));
  const pp = project ? `/${project.id}` : "";
  const path = prompt ? `${pp}/prompts/${prompt.id}` : "";
  const noticeSequence = useRef(0);
  function notify(key: MessageKey, params?: Params) {
    setNotice({ key, params, id: ++noticeSequence.current });
  }
  useEffect(() => {
    if (!notice) return;
    const timeout = window.setTimeout(() => setNotice(null), 4500);
    return () => window.clearTimeout(timeout);
  }, [notice]);
  const running = useRef(false);
  async function run(work: () => Promise<void>) {
    if (busy || running.current) return;
    running.current = true;
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      await work();
    } catch (e) {
      setError(e);
    } finally {
      running.current = false;
      setBusy(false);
    }
  }
  function reset() {
    setProject(null);
    setPrompt(null);
    setVersion(null);
    setActive(null);
    setDraft("");
    setName("");
    setCreating(false);
    setSearch("");
  }
  useEffect(() => {
    let alive = true;
    (async () => {
      try {
        const config = await fetch("/config.json").then((r) => {
          if (!r.ok) throw new ClientError("errors.config");
          return r.json();
        });
        const initial = normalize(
          localStorage.getItem("devbox-api") || config.api_base_url,
        );
        if (alive) {
          setBase(initial);
          setUrl(initial);
        }
      } catch (e) {
        if (alive) {
          setError(e);
          setSection("preferences");
        }
      }
    })();
    return () => {
      alive = false;
    };
  }, []);
  useEffect(() => {
    if (!base) return;
    let alive = true;
    setBusy(true);
    loadProjects(base)
      .then((projects) => {
        if (alive) setProjects(projects);
      })
      .catch((e) => {
        if (alive) setError(e);
      })
      .finally(() => {
        if (alive) setBusy(false);
      });
    return () => {
      alive = false;
    };
  }, [base]);
  useEffect(() => {
    const media = window.matchMedia("(prefers-color-scheme: dark)");
    const apply = () =>
      (document.documentElement.dataset.theme =
        theme === "system" ? (media.matches ? "dark" : "light") : theme);
    apply();
    media.addEventListener("change", apply);
    localStorage.setItem("devbox-theme", theme);
    return () => media.removeEventListener("change", apply);
  }, [theme]);
  useEffect(() => {
    const listener = (event: BeforeUnloadEvent) => {
      if (dirty) {
        event.preventDefault();
        event.returnValue = "";
      }
    };
    window.addEventListener("beforeunload", listener);
    return () => window.removeEventListener("beforeunload", listener);
  }, [dirty]);
  async function openProject(id: string) {
    const data = await request(base, `/${id}`);
    reset();
    setProject(data);
    updatePromptCount(id, data.prompts.length);
  }
  function updatePromptCount(id: string, count: number) {
    setProjects((current) =>
      current.map((p) => (p.id === id ? { ...p, promptCount: count } : p)),
    );
  }
  async function openPrompt(id: string) {
    const p = `${pp}/prompts/${id}`;
    const [detail, v] = await Promise.all([
      request(base, p),
      request(base, `${p}/active-version`),
    ]);
    setPrompt(detail);
    setVersion(v);
    setActive(v);
    setDraft(v.markdown);
    setCreating(false);
    setName("");
  }
  async function copy(text: string) {
    if (navigator.clipboard && window.isSecureContext)
      await navigator.clipboard.writeText(text);
    else {
      const input = document.createElement("textarea");
      input.value = text;
      document.body.append(input);
      input.select();
      const ok = document.execCommand("copy");
      input.remove();
      if (!ok) throw new ClientError("errors.copy");
    }
    notify("notice.copied");
  }
  const params = [
    ...new Set(
      [...draft.matchAll(/\{\{([A-Za-z_][A-Za-z0-9_]*)\}\}/g)].map((m) => m[1]),
    ),
  ];
  const example = JSON.stringify(
    {
      model: "codex",
      messages: [{ role: "user", content: t("editor.exampleMessage") }],
      prompt_id: prompt?.id,
      ...(active?.parameters.length
        ? {
            prompt_parameters: Object.fromEntries(
              active.parameters.map((p) => [p, ""]),
            ),
          }
        : {}),
    },
    null,
    2,
  );
  function navigate(next: Section) {
    if (next === section) return;
    if (guard()) {
      setSection(next);
      if (next === "mcps") setMcpsVisited(true);
      if (dirty) {
        setDraft(version?.markdown || "");
        setCreating(false);
        setName("");
      }
    }
  }
  async function submitDialog() {
    if (!dialog) return;
    const kind = dialog.kind;
    if (kind === "project") {
      const p = await request(base, "", "POST", { name: dialog.value });
      reset();
      setProjects([...projects, { ...p, promptCount: 0 }]);
      setProject({ ...p, prompts: [] });
    }
    if (kind === "rename-project") {
      const p = await request(base, pp, "PATCH", { name: dialog.value });
      setProjects(projects.map((x) => (x.id === p.id ? { ...x, ...p } : x)));
      setProject(project ? { ...project, name: p.name } : null);
    }
    if (kind === "rename-prompt") {
      const p = await request(base, path, "PATCH", { name: dialog.value });
      setPrompt(p);
      setProject(
        project
          ? {
              ...project,
              prompts: project.prompts.map((x) => (x.id === p.id ? p : x)),
            }
          : null,
      );
    }
    if (kind === "delete-project") {
      await request(base, pp, "DELETE");
      setProjects(projects.filter((x) => x.id !== project?.id));
      reset();
    }
    if (kind === "delete-prompt") {
      await request(base, path, "DELETE");
      if (project) updatePromptCount(project.id, project.prompts.length - 1);
      setProject(
        project
          ? {
              ...project,
              prompts: project.prompts.filter((x) => x.id !== prompt?.id),
            }
          : null,
      );
      setPrompt(null);
      setVersion(null);
      setActive(null);
      setDraft("");
    }
    setDialog(null);
    notify("notice.saved");
  }
  const errorText = error ? errorMessage(error, t) : "";
  return (
    <div className="shell">
      <a href="#main" className="skip">
        {t("common.skip")}
      </a>
      <Sidebar
        section={section}
        base={base}
        navigate={navigate}
        toggleTheme={() =>
          setTheme(
            document.documentElement.dataset.theme === "dark"
              ? "light"
              : "dark",
          )
        }
      />
      <div className="body">
        <header className="topbar">
          <span>
            <PanelLeftClose size={16} />
            {t("common.personal")} <ChevronRight size={13} />{" "}
            <strong>{t(`nav.${section}`)}</strong>
          </span>
          {(section === "prompts" || section === "preferences") && (
            <span className="local-badge">{t("common.library")}</span>
          )}
        </header>
        <main
          id="main"
          className={section === "chat" ? "chat-main" : undefined}
          tabIndex={-1}
        >
          <div hidden={section !== "chat"}>
            <Chat
              key={base}
              base={base}
              projects={projects}
              active={section === "chat"}
            />
          </div>
          {mcpsVisited && (
            <div hidden={section !== "mcps"}>
              <Mcps key={base} base={base} active={section === "mcps"} />
            </div>
          )}
          {(section === "prompts" || section === "preferences") && (
            <div className="page-heading">
              <div>
                <p className="eyebrow">
                  CODEX DEVBOX /{" "}
                  {section === "prompts"
                    ? t("page.library")
                    : t("page.settings")}
                </p>
                <h1>
                  {section === "prompts"
                    ? t("page.promptsTitle")
                    : t("page.preferencesTitle")}
                </h1>
                <p className="subtitle">
                  {section === "prompts"
                    ? t("page.promptsSubtitle")
                    : t("page.preferencesSubtitle")}
                </p>
              </div>
              {section === "prompts" && (
                <button
                  className="primary"
                  disabled={busy || !base}
                  onClick={() => {
                    if (guard()) setDialog({ kind: "project", value: "" });
                  }}
                >
                  <Plus size={16} />
                  {t("project.new")}
                </button>
              )}
            </div>
          )}
          {section === "preferences" ? (
            <Preferences
              url={url}
              setUrl={setUrl}
              theme={theme}
              setTheme={setTheme}
              busy={busy}
              saveConnection={() => {
                if (!guard()) return;
                run(async () => {
                  const next = normalize(url);
                  const projects = await loadProjects(next);
                  localStorage.setItem("devbox-api", next);
                  reset();
                  setProjects(projects);
                  setBase(next);
                  setUrl(next);
                  notify("notice.connectionSaved");
                });
              }}
              testConnection={() =>
                run(async () => {
                  await request(normalize(url));
                  notify("notice.connectionOk");
                })
              }
            />
          ) : section === "prompts" ? (
            <section className="library">
              <aside className="project-pane">
                <div className="pane-title">
                  <h2>{t("project.title")}</h2>
                  <span className="count">{n(projects.length)}</span>
                </div>
                <div className="project-list">
                  {projects.map((p) => (
                    <button
                      disabled={busy}
                      key={p.id}
                      aria-label={p.name}
                      aria-description={
                        p.promptCount == null
                          ? t("project.countUnavailable")
                          : t(
                              p.promptCount === 1
                                ? "project.promptCountOne"
                                : "project.promptCount",
                              { count: n(p.promptCount) },
                            )
                      }
                      className={
                        p.id === project?.id
                          ? "project-item selected"
                          : "project-item"
                      }
                      onClick={() => {
                        if (guard()) run(() => openProject(p.id));
                      }}
                    >
                      <Folder size={17} />
                      <span>{p.name}</span>
                      <span
                        className="count project-count"
                        aria-hidden="true"
                        title={
                          p.promptCount == null
                            ? t("project.countFailed")
                            : t(
                                p.promptCount === 1
                                  ? "project.promptCountOne"
                                  : "project.promptCount",
                                { count: n(p.promptCount) },
                              )
                        }
                      >
                        {p.promptCount == null ? "—" : n(p.promptCount)}
                      </span>
                      <ChevronRight size={14} />
                    </button>
                  ))}
                  {!projects.length && (
                    <p className="hint empty-small">{t("project.first")}</p>
                  )}
                </div>
                <div className="project-note">
                  <Layers size={20} />
                  <p>
                    {t("project.idea")}
                    <br />
                    {t("project.improve")}
                  </p>
                </div>
              </aside>
              <div className="workspace">
                {!project ? (
                  <div className="empty">
                    <span className="empty-icon">
                      <Folder size={32} />
                    </span>
                    <h2>{t("project.emptyTitle")}</h2>
                    <p>{t("project.emptyDescription")}</p>
                    <button
                      disabled={busy}
                      onClick={() => setDialog({ kind: "project", value: "" })}
                    >
                      <Plus size={16} />
                      {t("project.create")}
                    </button>
                  </div>
                ) : (
                  <>
                    <div className="project-header">
                      <div>
                        <p className="eyebrow">{t("project.label")}</p>
                        <h2>{project.name}</h2>
                      </div>
                      <div className="actions">
                        <button
                          disabled={busy}
                          aria-label={t("project.rename")}
                          onClick={() =>
                            setDialog({
                              kind: "rename-project",
                              value: project.name,
                            })
                          }
                        >
                          <Pencil size={15} />
                        </button>
                        <button
                          disabled={busy}
                          aria-label={t("project.delete")}
                          onClick={() => {
                            if (guard())
                              setDialog({
                                kind: "delete-project",
                                value: project.name,
                              });
                          }}
                        >
                          <Trash2 size={15} />
                        </button>
                        <button
                          className="primary"
                          disabled={busy}
                          onClick={() => {
                            if (guard()) {
                              setCreating(true);
                              setPrompt(null);
                              setVersion(null);
                              setActive(null);
                              setDraft("");
                              setName("");
                            }
                          }}
                        >
                          <Plus size={15} />
                          {t("prompt.new")}
                        </button>
                      </div>
                    </div>
                    <div className="prompt-workspace">
                      <aside className="prompt-pane">
                        <label className="search">
                          <Search size={16} />
                          <input
                            aria-label={t("prompt.search")}
                            placeholder={t("prompt.searchPlaceholder")}
                            value={search}
                            onChange={(e) => setSearch(e.target.value)}
                          />
                        </label>
                        <p className="nav-label">
                          {t("prompt.listLabel", {
                            count: n(project.prompts.length),
                          })}
                        </p>
                        {project.prompts
                          .filter((p) =>
                            p.name
                              .toLocaleLowerCase(language)
                              .includes(search.toLocaleLowerCase(language)),
                          )
                          .map((p) => (
                            <button
                              disabled={busy}
                              className={
                                p.id === prompt?.id
                                  ? "prompt-item selected"
                                  : "prompt-item"
                              }
                              key={p.id}
                              onClick={() => {
                                if (guard()) run(() => openPrompt(p.id));
                              }}
                            >
                              <Code2 size={16} />
                              <span>
                                {p.name}
                                <small>
                                  {t("prompt.activeVersion", {
                                    version: p.active_version,
                                  })}
                                </small>
                              </span>
                            </button>
                          ))}
                        {!project.prompts.some((p) =>
                          p.name
                            .toLocaleLowerCase(language)
                            .includes(search.toLocaleLowerCase(language)),
                        ) && (
                          <p className="hint empty-small">
                            {search ? t("prompt.noMatches") : t("prompt.empty")}
                          </p>
                        )}
                      </aside>
                      {!prompt && !creating ? (
                        <div className="empty editor-empty">
                          <Code2 size={30} />
                          <h3>{t("prompt.nextTitle")}</h3>
                          <p>{t("prompt.nextDescription")}</p>
                        </div>
                      ) : (
                        <section className="editor">
                          <div className="editor-heading">
                            <div>
                              <p className="eyebrow">
                                {creating
                                  ? t("prompt.newLabel")
                                  : t("prompt.activeLabel", {
                                      version: active?.version ?? "",
                                    })}
                              </p>
                              <h3>
                                {creating
                                  ? t("prompt.ideaTitle")
                                  : prompt?.name}
                              </h3>
                            </div>
                            {prompt && (
                              <div className="actions">
                                <button
                                  disabled={busy}
                                  aria-label={t("prompt.rename")}
                                  onClick={() =>
                                    setDialog({
                                      kind: "rename-prompt",
                                      value: prompt.name,
                                    })
                                  }
                                >
                                  <Pencil size={15} />
                                </button>
                                <button
                                  disabled={busy}
                                  aria-label={t("prompt.delete")}
                                  onClick={() => {
                                    if (guard())
                                      setDialog({
                                        kind: "delete-prompt",
                                        value: prompt.name,
                                      });
                                  }}
                                >
                                  <Trash2 size={15} />
                                </button>
                              </div>
                            )}
                          </div>
                          {prompt && (
                            <div className="prompt-identifier">
                              <code id="selected-prompt-id">{prompt.id}</code>
                              <button
                                type="button"
                                disabled={busy}
                                aria-describedby="selected-prompt-id"
                                onClick={() => run(() => copy(prompt.id))}
                              >
                                <Copy size={14} />
                                {t("prompt.copyId")}
                              </button>
                            </div>
                          )}
                          <form
                            onSubmit={(e) => {
                              e.preventDefault();
                              run(async () => {
                                if (creating) {
                                  const p = await request(
                                    base,
                                    `${pp}/prompts`,
                                    "POST",
                                    { name, markdown: draft },
                                  );
                                  setProject({
                                    ...project,
                                    prompts: [...project.prompts, p],
                                  });
                                  updatePromptCount(
                                    project.id,
                                    project.prompts.length + 1,
                                  );
                                  const first = {
                                    version: 1,
                                    markdown: draft,
                                    parameters: params,
                                  };
                                  setPrompt(p);
                                  setVersion(first);
                                  setActive(first);
                                  setCreating(false);
                                  setName("");
                                  notify("notice.promptCreated");
                                } else {
                                  const v = await request(
                                    base,
                                    `${path}/versions`,
                                    "POST",
                                    { markdown: draft },
                                  );
                                  setVersion(v);
                                  setDraft(v.markdown);
                                  setPrompt(
                                    prompt
                                      ? {
                                          ...prompt,
                                          versions: [
                                            ...prompt.versions,
                                            v.version,
                                          ],
                                        }
                                      : null,
                                  );
                                  notify("notice.versionSaved", {
                                    version: v.version,
                                  });
                                }
                              });
                            }}
                          >
                            {creating ? (
                              <>
                                <label htmlFor="prompt-name">
                                  {t("prompt.name")}
                                </label>
                                <input
                                  autoFocus
                                  id="prompt-name"
                                  disabled={busy}
                                  required
                                  maxLength={128}
                                  value={name}
                                  onChange={(e) => setName(e.target.value)}
                                />
                              </>
                            ) : (
                              <div className="version-bar">
                                <label htmlFor="version">
                                  {t("editor.version")}
                                </label>
                                <select
                                  id="version"
                                  disabled={busy}
                                  value={version?.version}
                                  onChange={(e) => {
                                    const n = e.target.value;
                                    if (guard())
                                      run(async () => {
                                        const v = await request(
                                          base,
                                          `${path}/versions/${n}`,
                                        );
                                        setVersion(v);
                                        setDraft(v.markdown);
                                      });
                                  }}
                                >
                                  {[...(prompt?.versions || [])]
                                    .sort((a, b) => b - a)
                                    .map((v) => (
                                      <option key={v} value={v}>
                                        v{v}
                                        {v === active?.version
                                          ? t("editor.activeOption")
                                          : ""}
                                      </option>
                                    ))}
                                </select>
                                <button
                                  type="button"
                                  disabled={
                                    busy || version?.version === active?.version
                                  }
                                  onClick={() =>
                                    run(async () => {
                                      const v = await request(
                                        base,
                                        `${path}/active-version`,
                                        "PUT",
                                        { version: version?.version },
                                      );
                                      setActive(v);
                                      setProject({
                                        ...project,
                                        prompts: project.prompts.map((p) =>
                                          p.id === prompt?.id
                                            ? {
                                                ...p,
                                                active_version: v.version,
                                              }
                                            : p,
                                        ),
                                      });
                                      setPrompt(
                                        prompt
                                          ? {
                                              ...prompt,
                                              active_version: v.version,
                                            }
                                          : null,
                                      );
                                      notify("notice.versionActivated", {
                                        version: v.version,
                                      });
                                    })
                                  }
                                >
                                  <Check size={14} />
                                  {t("editor.activate")}
                                </button>
                              </div>
                            )}
                            <div className="editor-tabs">
                              <label htmlFor="markdown">
                                {t("editor.content")}
                              </label>
                              <div>
                                <button
                                  type="button"
                                  className={!preview ? "selected" : ""}
                                  onClick={() => setPreview(false)}
                                >
                                  <Code2 size={14} />
                                  {t("editor.edit")}
                                </button>
                                <button
                                  type="button"
                                  className={preview ? "selected" : ""}
                                  onClick={() => setPreview(true)}
                                >
                                  <Eye size={14} />
                                  {t("editor.preview")}
                                </button>
                              </div>
                            </div>
                            <textarea
                              hidden={preview}
                              id="markdown"
                              disabled={busy}
                              required
                              maxLength={16384}
                              spellCheck={false}
                              placeholder={t("editor.placeholder")}
                              value={draft}
                              onChange={(e) => setDraft(e.target.value)}
                            />
                            {preview && (
                              <article className="markdown">
                                <Markdown
                                  skipHtml
                                  components={{
                                    img: ({ alt }) => (
                                      <span>
                                        {t("editor.image", { alt: alt || "" })}
                                      </span>
                                    ),
                                    a: ({ href, children }) => (
                                      <a
                                        href={href}
                                        target="_blank"
                                        rel="noopener noreferrer"
                                      >
                                        {children}
                                      </a>
                                    ),
                                  }}
                                >
                                  {draft || t("editor.previewEmpty")}
                                </Markdown>
                              </article>
                            )}
                            <div className="editor-meta">
                              <span>
                                {t("editor.characters", {
                                  count: n(draft.length),
                                  limit: n(16384),
                                })}
                              </span>
                              {dirty && (
                                <span className="unsaved">
                                  {t("editor.unsaved")}
                                </span>
                              )}
                            </div>
                            <div className="parameters">
                              <span>{t("editor.parameters")}</span>
                              {params.length ? (
                                params.map((p) => (
                                  <code key={p}>{`{{${p}}}`}</code>
                                ))
                              ) : (
                                <p>
                                  {t("editor.parameterHelp", {
                                    parameter: t("editor.parameterExample"),
                                  })}
                                </p>
                              )}
                            </div>
                            <div className="save-bar">
                              <span>
                                {creating
                                  ? t("editor.firstVersion")
                                  : t("editor.keepVersions")}
                              </span>
                              <button
                                className="primary"
                                disabled={
                                  busy ||
                                  !draft.trim() ||
                                  (creating ? !name.trim() : !dirty)
                                }
                              >
                                <Plus size={15} />
                                {creating
                                  ? t("prompt.create")
                                  : t("editor.saveVersion")}
                              </button>
                            </div>
                          </form>
                          {prompt && (
                            <details className="integration">
                              <summary>
                                {t("editor.integration")}{" "}
                                <span>
                                  {t("editor.activeVersionShort", {
                                    version: active?.version ?? "",
                                  })}
                                </span>
                              </summary>
                              <pre
                                tabIndex={0}
                                aria-label={t("editor.jsonExample")}
                              >
                                {example}
                              </pre>
                              <button onClick={() => run(() => copy(example))}>
                                <Copy size={14} />
                                {t("editor.copyJson")}
                              </button>
                            </details>
                          )}
                        </section>
                      )}
                    </div>
                  </>
                )}
              </div>
            </section>
          ) : null}
          {section !== "chat" && (
            <footer className="page-footer">
              <span>Codex Devbox</span>
              <span>{t("page.footer")}</span>
            </footer>
          )}
        </main>
      </div>
      <div className="toast-region">
        <Toast
          message={
            errorText && !dialog
              ? errorText
              : (notice ? t(notice.key, notice.params) : "") ||
                (busy && !dialog ? t("common.processing") : "")
          }
          kind={errorText && !dialog ? "error" : notice ? "success" : "loading"}
          notificationId={notice?.id}
          dismiss={
            errorText && !dialog
              ? () => setError(null)
              : notice
                ? () => setNotice(null)
                : undefined
          }
        />
      </div>
      {dialog && (
        <LibraryDialog
          dialog={dialog}
          busy={busy}
          error={errorText}
          clearError={() => setError(null)}
          close={() => setDialog(null)}
          setValue={(value) => setDialog({ ...dialog, value })}
          submit={() => run(submitDialog)}
        />
      )}
    </div>
  );
}
createRoot(document.getElementById("root")!).render(
  <I18nProvider>
    <App />
  </I18nProvider>,
);
