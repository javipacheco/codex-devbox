import { requestJson } from "./client";
import { ClientError } from "./errors";

export type Mcp = { id: string; name: string };
export type McpTools = { name: string; tools: string[] };
export type ManagedMcp = Mcp & McpTools & { url: string };

export async function listMcps(
  base: string,
  signal?: AbortSignal,
): Promise<Mcp[]> {
  try {
    const { servers } = await requestJson(
      `${base}/mcps`,
      "GET",
      undefined,
      signal,
    );
    return servers;
  } catch (error) {
    if (error instanceof ClientError && error.params?.status === 404) {
      throw new ClientError("mcp.catalogMissing", { base });
    }
    throw error;
  }
}

function chatMcpsKey(base: string, conversationId: string) {
  return `devbox-chat-mcps:${base}:${conversationId}`;
}

export function loadChatMcps(base: string, conversationId: string): string[] {
  try {
    const ids: unknown = JSON.parse(
      localStorage.getItem(chatMcpsKey(base, conversationId)) ?? "[]",
    );
    return Array.isArray(ids)
      ? [
          ...new Set(ids.filter((id): id is string => typeof id === "string")),
        ].slice(0, 8)
      : [];
  } catch {
    return [];
  }
}

export function saveChatMcps(
  base: string,
  conversationId: string,
  ids: string[],
) {
  try {
    const key = chatMcpsKey(base, conversationId);
    if (ids.length) localStorage.setItem(key, JSON.stringify(ids));
    else localStorage.removeItem(key);
  } catch {
    // The current selection still works when browser storage is unavailable.
  }
}

function secureUrl(url: URL) {
  return (
    url.protocol === "https:" ||
    ["localhost", "127.0.0.1", "[::1]"].includes(url.hostname)
  );
}

export function manageMcps(
  base: string,
  key: string,
  path: string,
  method = "GET",
  body?: unknown,
) {
  if (!secureUrl(new URL(base)) || !secureUrl(new URL(window.location.href)))
    throw new ClientError("mcp.secureConnection");
  return requestJson(`${base}/mcps${path}`, method, body, undefined, {
    "X-MCP-Admin-Key": key,
  });
}
