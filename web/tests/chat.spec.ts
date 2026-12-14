import { test, expect } from "@playwright/test";

const api = "http://127.0.0.1:18000/v1";

test("opens an API conversation after reload and continues it with the chosen model", async ({
  page,
  request,
}, testInfo) => {
  const title = `External conversation ${testInfo.project.name}`;
  const external = await request.post(`${api}/chat/completions`, {
    data: {
      model: "configured-model",
      messages: [{ role: "user", content: title }],
    },
  });
  expect(external.ok()).toBe(true);
  const { conversation_id: id } = await external.json();
  await page.goto("/");
  await expect(
    page.getByRole("heading", { name: "Chat", exact: true }),
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: new RegExp(title) }),
  ).toBeVisible();
  await page.reload();
  await expect(
    page.getByRole("heading", { name: "Chat", exact: true }),
  ).toBeVisible();
  await page.getByRole("button", { name: new RegExp(title) }).click();
  await expect(page.getByRole("article", { name: "Tú" })).toContainText(title);
  await expect(
    page.getByRole("combobox", { name: "Modelo", exact: true }),
  ).toHaveValue("configured-model");
  await page
    .getByRole("combobox", { name: "Modelo", exact: true })
    .selectOption("other-model");
  const composer = page.getByRole("textbox", { name: "Escribe un mensaje" });
  await composer.fill("RECALL");
  const outgoing = page.waitForRequest(
    (req) => req.url() === `${api}/chat/completions`,
  );
  await composer.press("Enter");
  expect((await outgoing).postDataJSON()).toEqual({
    conversation_id: id,
    stream: true,
    model: "other-model",
    messages: [{ role: "user", content: "RECALL" }],
  });
  await expect(page.getByText("Respuesta guardada.")).toBeVisible();
  const saved = await request
    .get(`${api}/conversations/${id}`)
    .then((r) => r.json());
  expect(saved).toMatchObject({ title, model: "other-model" });
  expect(saved.messages.at(-1).content).toContain(title);
  await expect(page.getByRole("article", { name: "Codex" })).toHaveCount(2);
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth),
  ).toBeLessThanOrEqual(page.viewportSize()!.width);
});

test("requires prompt parameters, streams a reply, stops safely and recovers from failure in English", async ({
  page,
  request,
}, testInfo) => {
  const name = `Stories ${testInfo.project.name}`;
  const project = await request.post(`${api}/prompt-projects`, {
    data: { name },
  });
  const { id: projectId } = await project.json();
  const prompt = await request.post(
    `${api}/prompt-projects/${projectId}/prompts`,
    {
      data: { name: "Narrator", markdown: "Tell stories in {{language}}." },
    },
  );
  const { id: promptId } = await prompt.json();

  await page.addInitScript(() => localStorage.setItem("devbox-language", "en"));
  await page.goto("/");
  await expect(
    page.getByRole("heading", { name: "Chat", exact: true }),
  ).toBeVisible();
  const composer = page.getByRole("textbox", { name: "Write a message" });
  await composer.fill("DELTA");
  await page
    .getByText("Use a saved prompt (optional)", { exact: true })
    .click();
  await page
    .getByRole("combobox", { name: "Project", exact: true })
    .selectOption({ label: name });
  await page
    .getByRole("combobox", { name: "Prompt", exact: true })
    .selectOption({ label: "Narrator" });
  const send = page.getByRole("button", { name: "Send", exact: true });
  await expect(send).toBeDisabled();
  await page.getByLabel("language", { exact: true }).fill("Spanish");
  await composer.fill("FAIL");
  await send.click();
  await expect(page.getByRole("alert")).toContainText(
    "Codex could not complete the reply.",
  );
  await expect(composer).toHaveValue("FAIL");
  await expect(page.getByLabel("language", { exact: true })).toHaveValue(
    "Spanish",
  );
  await composer.fill("DELTA");
  const streamed = page.waitForResponse(
    (response) =>
      response.url() === `${api}/chat/completions` &&
      response.request().method() === "POST",
  );
  const outgoing = page.waitForRequest(
    (req) => req.url() === `${api}/chat/completions`,
  );
  await send.click();
  expect((await outgoing).postDataJSON()).toEqual({
    model: "codex",
    stream: true,
    prompt_id: promptId,
    prompt_parameters: { language: "Spanish" },
    messages: [{ role: "user", content: "DELTA" }],
  });
  await expect(page.getByText("Reply saved.")).toBeVisible();
  await expect(page.getByRole("article", { name: "Codex" })).toHaveText(
    /Hello! DELTA/,
  );

  await composer.fill("TEXT_THEN_HANG");
  await send.click();
  await expect(
    page.getByRole("article", { name: "Codex" }).last(),
  ).toContainText("Hello! TEXT_THEN_HANG");
  await page.getByRole("button", { name: "Stop", exact: true }).click();
  await expect(
    page.getByText("Generation stopped. Your draft is still here."),
  ).toBeVisible();
  await expect(composer).toHaveValue("TEXT_THEN_HANG");
  await expect(page.getByRole("article", { name: "Codex" })).toHaveCount(1);

  await composer.fill("FAIL");
  await send.click();
  await expect(page.getByRole("alert")).toContainText(
    "Codex could not complete the reply.",
  );
  await expect(composer).toHaveValue("FAIL");

  await composer.fill("RECALL");
  await send.click();
  await expect(page.getByText("Reply saved.")).toBeVisible();
  await expect(
    page.getByRole("article", { name: "Codex" }).last(),
  ).toContainText("DELTA | RECALL");
  const id = (await streamed).headers()["x-conversation-id"];
  const result = await request
    .get(`${api}/conversations/${id}`)
    .then((response) => response.json());
  expect(result.messages[0]).toMatchObject({
    role: "system",
    content: "Tell stories in Spanish.",
  });
  expect(
    result.messages.map((message: { role: string }) => message.role),
  ).toEqual(["system", "user", "assistant", "user", "assistant"]);
});

test("uses saved history when the stream is lost after the API commits", async ({
  page,
}) => {
  await page.route(`${api}/chat/completions`, async (route) => {
    const response = await route.fetch();
    const raw = await response.text();
    await route.fulfill({
      response,
      body: raw.split("\n\n")[0] + "\n\n",
    });
  });
  await page.goto("/");
  await expect(
    page.getByRole("heading", { name: "Chat", exact: true }),
  ).toBeVisible();
  const composer = page.getByRole("textbox", { name: "Escribe un mensaje" });
  await composer.fill("Recover the turn");
  await page.getByRole("button", { name: "Enviar", exact: true }).click();
  await expect(page.getByText("Respuesta guardada.")).toBeVisible();
  await expect(composer).toHaveValue("");
  await expect(page.getByRole("article", { name: "Codex" })).toContainText(
    "Hello! Recover the turn",
  );
});
