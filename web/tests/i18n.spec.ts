import { test, expect } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";

const api = "http://127.0.0.1:18000/v1/prompt-projects";
test.beforeEach(async ({ request }) => {
  const { projects } = await request.get(api).then((r) => r.json());
  for (const project of projects) await request.delete(`${api}/${project.id}`);
});

test.describe("English browser", () => {
  test.use({ locale: "en-US" });
  test("English CRUD, versions, preview, notifications and accessible labels", async ({
    page,
    context,
  }) => {
    await context.grantPermissions(["clipboard-read", "clipboard-write"]);
    await page.goto("/");
    await expect(page.locator("html")).toHaveAttribute("lang", "en");
    await expect(page).toHaveTitle("Codex Devbox · Library");
    await page.getByRole("button", { name: "Prompts", exact: true }).click();
    await expect(
      page.getByRole("heading", {
        name: "Your best ideas start here.",
        exact: true,
      }),
    ).toBeVisible();
    await page
      .getByRole("button", { name: "New project", exact: true })
      .click();
    await page
      .getByRole("dialog")
      .getByLabel("Name", { exact: true })
      .fill("Proyecto sin traducir");
    await page
      .getByRole("dialog")
      .getByRole("button", { name: "Save", exact: true })
      .click();
    await page.getByRole("button", { name: "New prompt", exact: true }).click();
    await page
      .getByLabel("Prompt name", { exact: true })
      .fill("Mi prompt de prueba");
    await page
      .getByLabel("Content", { exact: true })
      .fill("Responde en {{idioma}}.\n\nTexto en español.");
    await page
      .getByRole("button", { name: "Create prompt", exact: true })
      .click();
    await expect(
      page.getByRole("heading", { name: "Mi prompt de prueba", exact: true }),
    ).toBeVisible();
    await expect(
      page
        .getByRole("button", { name: "Proyecto sin traducir", exact: true })
        .locator(".project-count"),
    ).toHaveText("1");
    await expect(page.getByLabel("Version", { exact: true })).toHaveValue("1");
    await page.getByRole("button", { name: "Preview", exact: true }).click();
    await expect(page.locator(".markdown")).toContainText("Texto en español.");
    await page.getByRole("button", { name: "Edit", exact: true }).click();
    await page
      .getByLabel("Content", { exact: true })
      .fill("# Instrucciones\nResponde en {{idioma}}.");
    await page
      .getByRole("button", { name: "Save new version", exact: true })
      .click();
    await expect(page.getByRole("status")).toContainText(
      "Version 2 saved. Activate it when ready.",
    );
    await expect(page.locator(".editor-heading")).toContainText("ACTIVE V1");
    await page
      .getByRole("button", { name: "Activate version", exact: true })
      .click();
    await expect(page.getByRole("status")).toContainText(
      "Version 2 activated.",
    );
    await expect(page.locator(".editor-heading")).toContainText("ACTIVE V2");
    await page.locator(".integration summary").click();
    await page.getByRole("button", { name: "Copy JSON", exact: true }).click();
    const example = JSON.parse(
      await page.evaluate(() => navigator.clipboard.readText()),
    );
    expect(example.messages[0].content).toBe("Write your message here.");
    expect(example.prompt_parameters).toEqual({ idioma: "" });
    await page.getByRole("button", { name: "Copy ID", exact: true }).click();
    await expect(page.getByRole("status")).toContainText(
      "Copied to clipboard.",
    );
    expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(
      example.prompt_id,
    );
    await page
      .getByRole("button", { name: "Rename prompt", exact: true })
      .click();
    await page
      .getByRole("dialog")
      .getByLabel("Name", { exact: true })
      .fill("Mi prompt renombrado");
    await page
      .getByRole("dialog")
      .getByRole("button", { name: "Save", exact: true })
      .click();
    await expect(
      page.getByRole("heading", { name: "Mi prompt renombrado", exact: true }),
    ).toBeVisible();
    await page.getByLabel("Search prompts", { exact: true }).fill("none");
    await expect(page.getByText("No matches found.")).toBeVisible();
    await page.getByLabel("Search prompts", { exact: true }).fill("");
    await page
      .getByRole("button", { name: "Delete prompt", exact: true })
      .click();
    await expect(page.getByRole("dialog")).toContainText(
      "“Mi prompt renombrado” and all its versions will be deleted. This cannot be undone.",
    );
    await page
      .getByRole("dialog")
      .getByRole("button", { name: "Cancel", exact: true })
      .click();
    await expect(page.getByLabel("Content", { exact: true })).toHaveValue(
      "# Instrucciones\nResponde en {{idioma}}.",
    );
    await page
      .getByRole("button", { name: "Delete prompt", exact: true })
      .click();
    await page
      .getByRole("dialog")
      .getByRole("button", { name: "Delete permanently", exact: true })
      .click();
    await expect(page.getByText("No prompts yet.")).toBeVisible();
    await page
      .getByRole("button", { name: "Rename project", exact: true })
      .click();
    await page
      .getByRole("dialog")
      .getByLabel("Name", { exact: true })
      .fill("Proyecto final");
    await page
      .getByRole("dialog")
      .getByRole("button", { name: "Save", exact: true })
      .click();
    await page
      .getByRole("button", { name: "Delete project", exact: true })
      .click();
    await expect(page.getByRole("dialog")).toContainText(
      "and all its prompts and versions",
    );
    await page
      .getByRole("dialog")
      .getByRole("button", { name: "Delete permanently", exact: true })
      .click();
    await expect(
      page.getByRole("heading", {
        name: "Make room for your ideas",
        exact: true,
      }),
    ).toBeVisible();
    await page
      .getByRole("button", { name: "Preferences", exact: true })
      .click();
    await expect(page.getByLabel("Language", { exact: true })).toHaveValue(
      "browser",
    );
    await page
      .getByLabel("API base URL", { exact: true })
      .fill("http://127.0.0.1:1/v1");
    await page
      .getByRole("button", { name: "Test connection", exact: true })
      .click();
    await expect(page.getByRole("alert")).toContainText(
      "Could not connect to the API.",
    );
    await page
      .getByRole("button", { name: "Dismiss error", exact: true })
      .click();
    await expect(page.locator(".toast--entering,.toast--exiting")).toHaveCount(
      0,
    );
    expect(
      (
        await new AxeBuilder({ page })
          .withTags(["wcag2a", "wcag2aa", "wcag21aa"])
          .analyze()
      ).violations,
    ).toEqual([]);
    expect(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= window.innerWidth,
      ),
    ).toBe(true);
  });
});

test.describe("Spanish browser", () => {
  test.use({ locale: "es-MX" });
  test("language changes immediately, persists, follows the browser and preserves user content", async ({
    page,
    request,
  }) => {
    const project = await request
      .post(api, { data: { name: "Proyecto original" } })
      .then((r) => r.json());
    const markdown = "Escribe en español para {{cliente}}.";
    const prompt = await request
      .post(`${api}/${project.id}/prompts`, {
        data: { name: "Prompt original", markdown },
      })
      .then((r) => r.json());
    await page.goto("/");
    await expect(page.locator("html")).toHaveAttribute("lang", "es");
    await expect(page).toHaveTitle("Codex Devbox · Biblioteca");
    await page.getByRole("button", { name: "Prompts", exact: true }).click();
    await page
      .getByRole("button", { name: "Proyecto original", exact: true })
      .click();
    await page.getByRole("button", { name: /Prompt original/ }).click();
    await page
      .getByRole("button", { name: "Preferencias", exact: true })
      .click();
    await page
      .getByRole("button", { name: "Probar conexión", exact: true })
      .click();
    await expect(page.getByRole("status")).toContainText("Conexión correcta.");
    await page.getByLabel("Idioma", { exact: true }).selectOption("en");
    await expect(page.locator("html")).toHaveAttribute("lang", "en");
    await expect(page.getByRole("status")).toContainText(
      "Connection successful.",
    );
    await page.getByRole("button", { name: "Prompts", exact: true }).click();
    await expect(page.getByLabel("Content", { exact: true })).toHaveValue(
      markdown,
    );
    await expect(page.locator(".prompt-identifier code")).toHaveText(prompt.id);
    await page
      .getByRole("button", { name: "Preferences", exact: true })
      .click();
    await page.reload();
    await expect(page.locator("html")).toHaveAttribute("lang", "en");
    await page
      .getByRole("button", { name: "Preferences", exact: true })
      .click();
    await expect(page.getByLabel("Language", { exact: true })).toHaveValue(
      "en",
    );
    await page.getByLabel("Language", { exact: true }).selectOption("es");
    await page.reload();
    await expect(page.locator("html")).toHaveAttribute("lang", "es");
    await page
      .getByRole("button", { name: "Preferencias", exact: true })
      .click();
    await expect(page.getByLabel("Idioma", { exact: true })).toHaveValue("es");
    await page.getByLabel("Idioma", { exact: true }).selectOption("browser");
    await page.getByRole("button", { name: "Prompts", exact: true }).click();
    await page
      .getByRole("button", { name: "Proyecto original", exact: true })
      .click();
    await page.getByRole("button", { name: /Prompt original/ }).click();
    await page
      .getByLabel("Contenido", { exact: true })
      .fill("Borrador sin guardar {{cliente}}");
    await page.evaluate(() => {
      Object.defineProperty(navigator, "languages", {
        configurable: true,
        value: ["en-GB"],
      });
      window.dispatchEvent(new Event("languagechange"));
    });
    await expect(page.locator("html")).toHaveAttribute("lang", "en");
    await expect(page.getByLabel("Content", { exact: true })).toHaveValue(
      "Borrador sin guardar {{cliente}}",
    );
    await expect(page.locator(".unsaved")).toHaveText("● Unsaved");
    page.once("dialog", async (dialog) => {
      expect(dialog.message()).toBe("You have unsaved changes. Discard them?");
      await dialog.dismiss();
    });
    await page
      .getByRole("button", { name: "Preferences", exact: true })
      .click();
    await expect(page.getByLabel("Content", { exact: true })).toHaveValue(
      "Borrador sin guardar {{cliente}}",
    );
    await page.getByLabel("Content", { exact: true }).fill(markdown);
    const stored = await request
      .get(`${api}/${project.id}/prompts/${prompt.id}/active-version`)
      .then((r) => r.json());
    expect(stored.markdown).toBe(markdown);
    expect(stored.version).toBe(1);
  });
});

test.describe("Unsupported browser", () => {
  test.use({ locale: "fr-FR" });
  test("falls back to English and an explicit choice takes priority", async ({
    page,
  }) => {
    await page.goto("/");
    await expect(page.locator("html")).toHaveAttribute("lang", "en");
    await page
      .getByRole("button", { name: "Preferences", exact: true })
      .click();
    await expect(page.getByLabel("Language", { exact: true })).toHaveValue(
      "browser",
    );
    await page.getByLabel("Language", { exact: true }).selectOption("es");
    await page.reload();
    await expect(page.locator("html")).toHaveAttribute("lang", "es");
    await page
      .getByRole("button", { name: "Preferencias", exact: true })
      .click();
    await page.getByLabel("Idioma", { exact: true }).selectOption("browser");
    await expect(page.locator("html")).toHaveAttribute("lang", "en");
    await page.evaluate(() => {
      Object.defineProperty(navigator, "languages", {
        configurable: true,
        value: ["fr-FR", "es-AR", "en-US"],
      });
      window.dispatchEvent(new Event("languagechange"));
    });
    await expect(page.locator("html")).toHaveAttribute("lang", "es");
    await page.evaluate(() =>
      localStorage.setItem("devbox-language", "unsupported"),
    );
    await page.reload();
    await expect(page.locator("html")).toHaveAttribute("lang", "en");
  });
});
