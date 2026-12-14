import type { MessageKey, Params, Translate } from "./i18n";

export class ClientError extends Error {
  constructor(
    public key: MessageKey,
    public params?: Params,
  ) {
    super(key);
  }
}
export function errorMessage(error: unknown, t: Translate): string {
  return error instanceof ClientError
    ? t(error.key, error.params)
    : t("errors.generic");
}
export const apiErrorKeys: Record<string, MessageKey> = {
  project_not_found: "errors.projectMissing",
  prompt_not_found: "errors.promptMissing",
  version_not_found: "errors.versionMissing",
  prompt_storage_unavailable: "errors.storage",
  invalid_request: "errors.invalidRequest",
  invalid_prompt_parameters: "chat.invalidParameters",
  prompt_message_limit: "chat.promptTooLong",
  conversation_not_found: "chat.conversationMissing",
  codex_error: "chat.generationFailed",
  codex_timeout: "errors.timeout",
  mcp_admin_key_invalid: "mcp.invalidKey",
  mcp_admin_disabled: "mcp.adminDisabled",
  mcp_connection_failed: "mcp.connectionFailed",
  mcp_not_found: "mcp.missing",
  mcp_tools_invalid: "mcp.invalidTools",
  mcp_backend_unsupported: "mcp.backendUnsupported",
};
