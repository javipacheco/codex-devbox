import { ClientError, apiErrorKeys } from "./errors";
export type Project = { id: string; name: string; promptCount?: number | null };
export type Prompt = {
  id: string;
  name: string;
  active_version: number;
  versions: number[];
};
export type Version = {
  version: number;
  markdown: string;
  parameters: string[];
};
export const normalize = (value: string) => {
  if (/[\\\s?#]/.test(value)) throw new ClientError("errors.urlCharacters");
  let url: URL;
  try {
    url = new URL(value);
  } catch {
    throw new ClientError("errors.urlInvalid");
  }
  if (
    !["http:", "https:"].includes(url.protocol) ||
    url.username ||
    url.password ||
    url.search ||
    url.hash ||
    !url.pathname.replace(/\/$/, "").endsWith("/v1")
  )
    throw new ClientError("errors.urlInvalid");
  return url.href.replace(/\/$/, "");
};
export async function request(
  base: string,
  path = "",
  method = "GET",
  body?: unknown,
) {
  const data = await requestJson(
    `${base}/prompt-projects${path}`,
    method,
    body,
  );
  if (
    path === "" &&
    method === "GET" &&
    (!Array.isArray(data.projects) ||
      data.projects.some(
        (item: unknown) =>
          typeof item !== "object" ||
          item === null ||
          !("id" in item) ||
          !("name" in item) ||
          typeof item.id !== "string" ||
          typeof item.name !== "string",
      ))
  ) {
    throw new ClientError("errors.incompatible");
  }
  return data;
}

export async function requestJson(
  url: string,
  method = "GET",
  body?: unknown,
  signal?: AbortSignal,
  headers?: HeadersInit,
) {
  let response: Response;
  try {
    response = await fetch(url, {
      method,
      headers: {
        ...Object.fromEntries(new Headers(headers)),
        ...(body === undefined ? {} : { "Content-Type": "application/json" }),
      },
      redirect: headers ? "error" : "follow",
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: signal
        ? AbortSignal.any([signal, AbortSignal.timeout(15000)])
        : AbortSignal.timeout(15000),
    });
  } catch (error) {
    throw new ClientError(
      error instanceof Error && error.name === "TimeoutError"
        ? "errors.timeout"
        : "errors.network",
    );
  }
  if (response.status === 204) return;
  const data = await response.json().catch(() => null);
  if (!response.ok || !data) {
    throw apiError(data?.error?.code, response.status);
  }
  return data;
}

export function apiError(code: unknown, status: number) {
  const key =
    typeof code === "string" && Object.hasOwn(apiErrorKeys, code)
      ? apiErrorKeys[code]
      : status >= 500
        ? "errors.unavailable"
        : "errors.request";
  return new ClientError(key, { status });
}

export async function loadProjects(base: string): Promise<Project[]> {
  const { projects } = await request(base);
  return Promise.all(
    projects.map(async (project: Project) => {
      try {
        const detail = await request(
          base,
          `/${encodeURIComponent(project.id)}`,
        );
        if (!Array.isArray(detail.prompts))
          throw new Error("Invalid project detail");
        return { ...project, promptCount: detail.prompts.length };
      } catch {
        return { ...project, promptCount: null };
      }
    }),
  );
}
