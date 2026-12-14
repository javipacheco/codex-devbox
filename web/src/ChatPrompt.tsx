import { useEffect, useState, type Dispatch, type SetStateAction } from "react";
import { SlidersHorizontal } from "lucide-react";
import { requestJson, type Project, type Prompt, type Version } from "./client";
import { errorMessage } from "./errors";
import { useI18n } from "./i18n";

export type PromptSelection = {
  id: string;
  version: Version | null;
  values: Record<string, string>;
};

type Props = {
  base: string;
  projects: Project[];
  selection: PromptSelection | null;
  select: Dispatch<SetStateAction<PromptSelection | null>>;
  disabled: boolean;
};

export function ChatPrompt({
  base,
  projects,
  selection,
  select,
  disabled,
}: Props) {
  const { t } = useI18n();
  const [project, setProject] = useState("");
  const [prompts, setPrompts] = useState<Prompt[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [refresh, setRefresh] = useState(0);
  const promptId = selection?.id;

  useEffect(() => {
    if (!project) return;
    const controller = new AbortController();
    requestJson(
      `${base}/prompt-projects/${project}`,
      "GET",
      undefined,
      controller.signal,
    )
      .then(({ prompts }: { prompts: Prompt[] }) => {
        if (!controller.signal.aborted) setPrompts(prompts);
      })
      .catch((error: unknown) => {
        if (!controller.signal.aborted) setError(error);
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [base, project]);

  useEffect(() => {
    if (!promptId) return;
    const controller = new AbortController();
    requestJson(
      `${base}/prompt-projects/${project}/prompts/${promptId}/active-version`,
      "GET",
      undefined,
      controller.signal,
    )
      .then((version: Version) => {
        if (!controller.signal.aborted)
          select((current) =>
            current?.id === promptId ? { ...current, version } : current,
          );
      })
      .catch((error: unknown) => {
        if (!controller.signal.aborted) setError(error);
      });
    return () => controller.abort();
  }, [base, project, promptId, refresh, select]);

  return (
    <details className="chat-prompt" open={selection ? true : undefined}>
      <summary>
        <SlidersHorizontal size={16} aria-hidden="true" />
        {selection
          ? prompts.find((prompt) => prompt.id === selection.id)?.name
          : t("chat.optionalPrompt")}
      </summary>
      <fieldset disabled={disabled}>
        <div className="chat-prompt-selectors">
          <label>
            {t("chat.project")}
            <select
              value={project}
              onChange={(event) => {
                const next = event.target.value;
                setProject(next);
                setPrompts([]);
                setLoading(Boolean(next));
                setError(null);
                select(null);
              }}
            >
              <option value="">{t("chat.noProject")}</option>
              {projects.map(({ id, name }) => (
                <option key={id} value={id}>
                  {name}
                </option>
              ))}
            </select>
          </label>
          <label>
            {t("chat.prompt")}
            <select
              value={promptId ?? ""}
              disabled={!project || loading}
              onChange={(event) => {
                const id = event.target.value;
                setError(null);
                select(id ? { id, version: null, values: {} } : null);
              }}
            >
              <option value="">{t("chat.noPrompt")}</option>
              {prompts.map(({ id, name }) => (
                <option key={id} value={id}>
                  {name}
                </option>
              ))}
            </select>
          </label>
        </div>
        {selection?.version && (
          <div className="chat-parameters">
            {selection.version.parameters.map((name) => (
              <label key={name}>
                {name}
                <input
                  required
                  value={
                    Object.hasOwn(selection.values, name)
                      ? selection.values[name]
                      : ""
                  }
                  onChange={(event) =>
                    select({
                      ...selection,
                      values: {
                        ...selection.values,
                        [name]: event.target.value,
                      },
                    })
                  }
                />
              </label>
            ))}
          </div>
        )}
        {!!error && (
          <p className="chat-error" role="alert">
            {errorMessage(error, t)}
          </p>
        )}
        {selection && (
          <button
            type="button"
            className="chat-refresh-prompt"
            onClick={() => {
              setError(null);
              select({ ...selection, version: null });
              setRefresh((current) => current + 1);
            }}
          >
            {t("chat.refreshPrompt")}
          </button>
        )}
      </fieldset>
    </details>
  );
}
