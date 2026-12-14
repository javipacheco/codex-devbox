import { expect, test } from "@playwright/test";

const api = "http://127.0.0.1:18000/v1";
const headers = { "X-MCP-Admin-Key": "local-web-test-key" };

test.beforeEach(async ({ request }) => {
  const { servers } = await request
    .get(`${api}/mcps/admin`, { headers })
    .then((res) => res.json());
  for (const { id } of servers)
    await request.delete(`${api}/mcps/${id}`, { headers });
});

for (const language of ["en", "es"] as const) {
  test(`manages MCPs with an in-memory key and selects a server in ${language}`, async ({
    page,
  }, testInfo) => {
    const es = language === "es";
    await page.addInitScript(
      (lang) => localStorage.setItem("devbox-language", lang),
      language,
    );
    await page.goto("/");
    const nav = () => page.getByRole("button", { name: "MCPs", exact: true });
    const button = (en: string, spanish: string) =>
      page.getByRole("button", {
        name: es ? spanish : en,
        exact: true,
      });
    async function unlock(key: string) {
      await page
        .getByLabel(es ? "Clave de administración" : "Administration key")
        .fill(key);
      await button("Unlock", "Desbloquear").click();
    }

    await nav().click();
    await button("Manage MCPs", "Administrar MCPs").click();
    await unlock("wrong");
    await expect(page.getByRole("alert")).toBeVisible();
    await unlock(headers["X-MCP-Admin-Key"]);
    await button("Add MCP", "Añadir MCP").click();
    await page
      .getByLabel(es ? "URL del MCP (HTTPS)" : "MCP URL (HTTPS)")
      .fill("https://docs.example.com/mcp");
    await button("Test connection", "Probar conexión").click();
    await page.getByRole("checkbox", { name: "lookup" }).check();
    await button("Save", "Guardar").click();
    await expect(
      page.getByRole("heading", { name: "Public Docs" }),
    ).toBeVisible();

    const entry = page.getByRole("listitem").filter({ hasText: "Public Docs" });
    await expect(entry.getByText("https://docs.example.com/mcp")).toBeVisible();
    await expect(
      entry.getByText(es ? "1 herramienta habilitada" : "1 tool enabled"),
    ).toBeVisible();
    const id = entry.locator("code");
    await expect(id).toBeHidden();
    await entry.getByText(es ? "ID de API" : "API ID", { exact: true }).click();
    await expect(id).toBeVisible();
    await expect(id).toHaveText(/^[0-9a-f-]{36}$/);
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth),
    ).toBeLessThanOrEqual(page.viewportSize()!.width);

    await button("Edit MCP", "Editar MCP").click();
    await page
      .getByLabel(es ? "Nombre" : "Name", { exact: true })
      .fill("Docs updated");
    await button("Save", "Guardar").click();
    await expect(
      page.getByRole("heading", { name: "Docs updated" }),
    ).toBeVisible();

    await button("Chat", "Chat").click();
    await page
      .getByText(
        es ? "MCPs de esta conversación (0)" : "MCPs for this conversation (0)",
        { exact: true },
      )
      .click();
    await page.getByRole("checkbox", { name: "Docs updated" }).check();
    const composer = page.getByRole("textbox", {
      name: es ? "Escribe un mensaje" : "Write a message",
    });
    const title = `PUBLIC_MCP_WAIT ${language} ${testInfo.project.name}`;
    await composer.fill(title);
    const outgoing = page.waitForRequest(
      (req) => req.url() === `${api}/chat/completions`,
    );
    await composer.press("Enter");
    const sent = (await outgoing).postDataJSON();
    expect(sent.mcp_ids).toHaveLength(1);
    expect(sent.stream_options).toEqual({ include_events: true });
    const activity = page.getByRole("region", {
      name: es ? "Actividad de MCP" : "MCP activity",
    });
    await expect(activity.getByText(es ? "En curso" : "Running")).toBeVisible();
    await expect(activity.getByText("Docs updated")).toBeVisible();
    await expect(activity.getByText("lookup", { exact: true })).toBeVisible();
    await expect(
      activity.getByText(es ? "Completada" : "Completed", { exact: true }),
    ).toBeVisible();
    await expect(
      page.getByText(es ? "Respuesta guardada." : "Reply saved."),
    ).toBeVisible();

    const table = page.getByRole("table");
    await expect(
      table.getByRole("columnheader", { name: "Endpoint" }),
    ).toBeVisible();
    await expect(table.getByRole("cell", { name: "/responses" })).toBeVisible();
    const checkbox = page.getByRole("checkbox", { name: "Docs updated" });
    await expect(checkbox).toBeChecked();
    const followup = page.waitForRequest(
      (req) => req.url() === `${api}/chat/completions`,
    );
    await composer.fill("PUBLIC_MCP");
    await composer.press("Enter");
    expect((await followup).postDataJSON()).toMatchObject({
      conversation_id: expect.any(String),
      mcp_ids: sent.mcp_ids,
    });
    await expect(
      page.getByText(es ? "Respuesta guardada." : "Reply saved."),
    ).toBeVisible();

    await nav().click();
    await expect(button("Delete MCP", "Eliminar MCP")).toBeVisible();
    await page.reload();
    await button("Chat", "Chat").click();
    await page.getByRole("button", { name: new RegExp(title) }).click();
    await expect(
      page.getByRole("table").getByRole("cell", { name: "/responses" }),
    ).toBeVisible();
    const selector = (count: number) =>
      page.getByText(
        es
          ? `MCPs de esta conversación (${count})`
          : `MCPs for this conversation (${count})`,
        { exact: true },
      );
    await selector(1).click();
    await expect(checkbox).toBeChecked();
    await checkbox.uncheck();
    await expect(selector(0)).toBeVisible();
    await page.reload();
    await button("Chat", "Chat").click();
    await page.getByRole("button", { name: new RegExp(title) }).click();
    await expect(selector(0)).toBeVisible();
    await nav().click();
    await expect(button("Delete MCP", "Eliminar MCP")).toHaveCount(0);
    await button("Manage MCPs", "Administrar MCPs").click();
    await unlock(headers["X-MCP-Admin-Key"]);
    page.once("dialog", (dialog) => dialog.accept());
    await button("Delete MCP", "Eliminar MCP").click();
    await expect(
      page.getByRole("heading", { name: "Docs updated" }),
    ).toHaveCount(0);
  });
}

test("reports a missing MCP route without showing an empty catalog", async ({
  page,
}) => {
  await page.route(`${api}/mcps`, (route) =>
    route.fulfill({ status: 404, json: { error: { code: null } } }),
  );
  await page.goto("/");
  await page.getByRole("button", { name: "MCPs", exact: true }).click();
  await expect(page.getByRole("alert")).toContainText(
    "La API en http://127.0.0.1:18000/v1 devolvió un 404 al cargar el catálogo de MCPs",
  );
  await expect(page.getByText("Todavía no hay MCPs guardados.")).toHaveCount(0);
});
