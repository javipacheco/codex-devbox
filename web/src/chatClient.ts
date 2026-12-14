import { apiError, requestJson } from "./client";
import { ClientError } from "./errors";

export type Message = {
  role: "user" | "assistant" | "system" | "developer";
  content: string;
  created: number;
};

export type Conversation = {
  id: string;
  title: string | null;
  model: string;
  updated: number;
  last_turn_incomplete: boolean;
};

export type ConversationDetail = Conversation & { messages: Message[] };

export type HistoryPage = {
  data: Conversation[];
  offset: number;
  limit: number;
  has_more: boolean;
};

export type Turn = {
  model: string;
  messages: [{ role: "user"; content: string }];
  conversation_id?: string;
  prompt_id?: string;
  mcp_ids?: string[];
  prompt_parameters?: Record<string, string>;
};

export function history(
  base: string,
  offset = 0,
  signal?: AbortSignal,
): Promise<HistoryPage> {
  return requestJson(
    `${base}/conversations?limit=20&offset=${offset}`,
    "GET",
    undefined,
    signal,
  );
}

export function conversation(
  base: string,
  id: string,
): Promise<ConversationDetail> {
  return requestJson(`${base}/conversations/${encodeURIComponent(id)}`);
}

export async function modelIds(
  base: string,
  signal: AbortSignal,
): Promise<string[]> {
  const { data } = await requestJson(
    `${base}/models`,
    "GET",
    undefined,
    signal,
  );
  return [
    ...new Set<string>([
      "codex",
      ...data.map((model: { id: string }) => model.id),
    ]),
  ];
}

export type McpToolEvent = {
  type: "mcp_tool_call";
  id: string;
  mcp_id: string;
  server_name: string;
  tool: string;
  status: "in_progress" | "completed" | "failed";
};

type Frame = {
  model?: string;
  conversation_id?: string;
  error?: { code: string };
  codex_event?: {
    item?: McpToolEvent | { type: "web_search" | "python_execution" };
  };
  choices?: { delta?: { content?: string }; finish_reason?: string | null }[];
};

export async function streamTurn(
  base: string,
  turn: Turn,
  signal: AbortSignal,
  onFrame: (frame: Frame) => void,
) {
  let response: Response;
  try {
    response = await fetch(`${base}/chat/completions`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        ...turn,
        stream: true,
        ...(turn.mcp_ids?.length && {
          stream_options: { include_events: true },
        }),
      }),
      signal,
    });
  } catch {
    throw new ClientError("errors.network");
  }
  if (!response.ok) {
    const data = await response.json().catch(() => null);
    throw apiError(data?.error?.code, response.status);
  }
  if (
    !response.body ||
    !response.headers.get("content-type")?.startsWith("text/event-stream")
  ) {
    throw new ClientError("chat.streamInterrupted");
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let finished = false;
  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) throw new ClientError("chat.streamInterrupted");

      buffer += decoder.decode(value, { stream: true });
      const frames = buffer.split(/\r?\n\r?\n/);
      buffer = frames.pop() ?? "";
      for (const raw of frames) {
        const data = raw
          .split(/\r?\n/)
          .filter((line) => line.startsWith("data:"))
          .map((line) => line.slice(5).replace(/^ /, ""))
          .join("\n");
        if (!data) continue;
        if (data === "[DONE]") {
          if (finished) return;
          throw new ClientError("chat.streamInterrupted");
        }
        let frame: Frame;
        try {
          frame = JSON.parse(data);
        } catch {
          throw new ClientError("chat.streamInterrupted");
        }
        if (frame.error) throw apiError(frame.error.code, 502);
        onFrame(frame);
        if (frame.choices?.some((choice) => choice.finish_reason === "stop"))
          finished = true;
      }
    }
  } finally {
    await reader.cancel().catch(() => {});
    reader.releaseLock();
  }
}
