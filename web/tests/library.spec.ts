import AxeBuilder from "@axe-core/playwright";
import { test, expect } from "@playwright/test";
const api = "http://127.0.0.1:18000/v1/prompt-projects";
test.beforeEach(async ({ request }) => {
  const data = await request.get(api).then((r) => r.json());
  for (const p of data.projects) await request.delete(`${api}/${p.id}`);
});
test("CRUD, versions, preview, parameters, copies and confirmations", async ({
  page,
  context,
  request,
}, testInfo) => {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  await page.goto("/");
  await page.getByRole("button", { name: "Prompts", exact: true }).click();
  await page
    .getByRole("button", { name: "Nuevo proyecto", exact: true })
    .click();
  await page
    .getByRole("dialog")
    .getByLabel("Nombre", { exact: true })
    .fill("Producto");
  await page
    .getByRole("dialog")
    .getByRole("button", { name: "Guardar", exact: true })
    .click();
  await expect(
    page.getByRole("heading", { name: "Producto", exact: true }),
  ).toBeVisible();
  await expect(
    page
      .getByRole("button", { name: "Producto", exact: true })
      .locator(".project-count"),
  ).toHaveText("0");
  await page.getByRole("button", { name: "Nuevo prompt", exact: true }).click();
  await page
    .getByLabel("Nombre del prompt", { exact: true })
    .fill("Estrategia de producto");
  await page
    .getByLabel("Contenido", { exact: true })
    .fill(
      "# Tu próximo lanzamiento\n\nDiseña una estrategia para {{producto}} en {{idioma}}.\n\n- Define el objetivo\n- Identifica a tu audiencia\n- Propón tres acciones concretas",
    );
  await page.getByRole("button", { name: "Crear prompt", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: "Estrategia de producto", exact: true }),
  ).toBeVisible();
  await expect(
    page
      .getByRole("button", { name: "Producto", exact: true })
      .locator(".project-count"),
  ).toHaveText("1");
  const selectedId = await page.locator(".prompt-identifier code").innerText();
  await expect(page.locator(".integration")).not.toHaveAttribute("open");
  await page.clock.install();
  await page.getByRole("button", { name: "Copiar ID", exact: true }).click();
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(
    selectedId,
  );
  const toast = page.locator(".toast--success");
  await expect(toast).toHaveText("Copiado al portapapeles.");
  await expect(toast).toHaveAttribute("data-state", "visible");
  const viewport = page.viewportSize()!;
  const toastBox = (await toast.boundingBox())!;
  expect(
    Math.abs(toastBox.x + toastBox.width / 2 - viewport.width / 2),
  ).toBeLessThan(2);
  expect(toastBox.y).toBeGreaterThanOrEqual(16);
  expect(toastBox.y).toBeLessThanOrEqual(40);
  const headingTop = await page
    .locator(".editor-heading")
    .evaluate((node) => node.getBoundingClientRect().top + window.scrollY);
  await page
    .getByRole("button", { name: "Cerrar notificación", exact: true })
    .click();
  await expect(toast).toHaveAttribute("data-state", "exiting");
  await page.clock.fastForward(181);
  await expect(toast).toHaveCount(0);
  expect(
    await page
      .locator(".editor-heading")
      .evaluate((node) => node.getBoundingClientRect().top + window.scrollY),
  ).toBe(headingTop);
  await page.getByRole("button", { name: "Copiar ID", exact: true }).click();
  await page.clock.fastForward(3000);
  await page.getByRole("button", { name: "Copiar ID", exact: true }).click();
  await page.clock.fastForward(2000);
  await expect(toast).toBeVisible();
  await page.clock.fastForward(3000);
  await page.clock.fastForward(181);
  await expect(toast).toHaveCount(0);
  await page.clock.resume();
  const headingBox = await page.locator(".editor-heading").boundingBox();
  const idBox = await page.locator(".prompt-identifier").boundingBox();
  const versionBox = await page.locator(".version-bar").boundingBox();
  expect(idBox!.y).toBeGreaterThanOrEqual(headingBox!.y + headingBox!.height);
  expect(idBox!.y + idBox!.height).toBeLessThanOrEqual(versionBox!.y);
  await expect(page.getByLabel("Versión", { exact: true })).toHaveValue("1");
  await page
    .getByLabel("Contenido", { exact: true })
    .fill(
      "# Una nueva versión\n\nResponde en {{idioma}}.\n\n<script>window.pwned=true</script>\n\n[bad](javascript:alert(1))",
    );
  await page.getByRole("button", { name: "Vista previa", exact: true }).click();
  await expect(page.locator(".markdown h1")).toHaveText("Una nueva versión");
  expect(await page.evaluate(() => Object.hasOwn(window, "pwned"))).toBe(false);
  expect(await page.locator(".markdown a").getAttribute("href")).not.toContain(
    "javascript:",
  );
  await page
    .getByRole("button", { name: "Guardar nueva versión", exact: true })
    .click();
  await expect(page.getByLabel("Versión", { exact: true })).toHaveValue("2");
  await expect(page.locator(".editor-heading")).toContainText("ACTIVA V1");
  await page
    .getByRole("button", { name: "Activar versión", exact: true })
    .click();
  await expect(page.locator(".editor-heading")).toContainText("ACTIVA V2");
  await page.getByLabel("Versión", { exact: true }).selectOption("1");
  await page.getByRole("button", { name: "Editar", exact: true }).click();
  await expect(page.getByLabel("Contenido", { exact: true })).toContainText(
    "Tu próximo lanzamiento",
  );
  await page.getByLabel("Contenido", { exact: true }).fill("Unsaved draft");
  page.once("dialog", (dialog) => dialog.dismiss());
  await page.getByRole("button", { name: "Preferencias", exact: true }).click();
  await expect(page.getByLabel("Contenido", { exact: true })).toHaveValue(
    "Unsaved draft",
  );
  page.once("dialog", (dialog) => dialog.accept());
  await page.getByLabel("Versión", { exact: true }).selectOption("2");
  await page
    .getByRole("button", { name: "Renombrar prompt", exact: true })
    .click();
  await page
    .getByRole("dialog")
    .getByLabel("Nombre", { exact: true })
    .fill("Brief de lanzamiento");
  await page
    .getByRole("dialog")
    .getByRole("button", { name: "Guardar", exact: true })
    .click();
  await expect(
    page.getByRole("heading", { name: "Brief de lanzamiento", exact: true }),
  ).toBeVisible();
  await page.locator(".integration summary").click();
  await page.getByRole("button", { name: "Copiar JSON", exact: true }).click();
  const copied = JSON.parse(
    await page.evaluate(() => navigator.clipboard.readText()),
  );
  expect(copied.prompt_parameters).toEqual({ idioma: "" });
  expect(copied.prompt_id).toBe(selectedId);
  await expect(
    page
      .getByRole("button", { name: "Producto", exact: true })
      .locator(".project-count"),
  ).toHaveText("1");
  await page.getByRole("button", { name: "Copiar ID", exact: true }).click();
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(
    copied.prompt_id,
  );
  await page.getByLabel("Buscar prompts").fill("sin coincidencia");
  await expect(page.getByText("No hay coincidencias.")).toBeVisible();
  await page.getByLabel("Buscar prompts").fill("");
  await expect(
    page.getByRole("button", { name: "Nuevo proyecto", exact: true }),
  ).toBeEnabled();
  await page
    .getByLabel("Contenido", { exact: true })
    .fill(
      "# Tu próximo lanzamiento\n\nDiseña una estrategia para {{producto}} en {{idioma}}.\n\n- Define el objetivo\n- Identifica a tu audiencia\n- Propón tres acciones concretas",
    );
  await page
    .getByRole("button", { name: "Guardar nueva versión", exact: true })
    .click();
  await expect(
    page.getByRole("button", { name: "Nuevo proyecto", exact: true }),
  ).toBeEnabled();
  await page.getByLabel("Buscar prompts").blur();
  await page.evaluate(() => {
    if (document.activeElement instanceof HTMLElement)
      document.activeElement.blur();
    window.scrollTo(0, 0);
  });
  await expect(page.locator(".toast--entering,.toast--exiting")).toHaveCount(0);
  expect(
    (
      await new AxeBuilder({ page })
        .withTags(["wcag2a", "wcag2aa", "wcag21aa"])
        .analyze()
    ).violations,
  ).toEqual([]);
  await page.screenshot({
    path: `test-results/library-${testInfo.project.name}.png`,
    fullPage: true,
  });
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= window.innerWidth,
    ),
  ).toBe(true);
  await page
    .getByRole("button", { name: "Borrar prompt", exact: true })
    .click();
  await page
    .getByRole("dialog")
    .getByRole("button", { name: "Cancelar", exact: true })
    .click();
  await expect(
    page.getByRole("heading", { name: "Brief de lanzamiento", exact: true }),
  ).toBeVisible();
  await page
    .getByRole("button", { name: "Borrar prompt", exact: true })
    .click();
  await page
    .getByRole("dialog")
    .getByRole("button", { name: "Borrar definitivamente", exact: true })
    .click();
  await expect(page.getByText("Todavía no hay prompts.")).toBeVisible();
  await expect(
    page
      .getByRole("button", { name: "Producto", exact: true })
      .locator(".project-count"),
  ).toHaveText("0");
  await page
    .getByRole("button", { name: "Renombrar proyecto", exact: true })
    .click();
  await page
    .getByRole("dialog")
    .getByLabel("Nombre", { exact: true })
    .fill("Proyecto actualizado");
  await page
    .getByRole("dialog")
    .getByRole("button", { name: "Guardar", exact: true })
    .click();
  await expect(
    page.getByRole("heading", { name: "Proyecto actualizado", exact: true }),
  ).toBeVisible();
  await page
    .getByRole("button", { name: "Borrar proyecto", exact: true })
    .click();
  await page
    .getByRole("dialog")
    .getByRole("button", { name: "Borrar definitivamente", exact: true })
    .click();
  await expect(page.getByText("Haz sitio a tus ideas")).toBeVisible();
  expect((await request.get(api).then((r) => r.json())).projects).toHaveLength(
    0,
  );
  expect(errors).toEqual([]);
});

test("preferences, themes, failed connection, keyboard and pending drafts", async ({
  page,
  request,
}, testInfo) => {
  const project = await request
    .post(api, { data: { name: "Diseño" } })
    .then((r) => r.json());
  await request.post(`${api}/${project.id}/prompts`, {
    data: {
      name: "Revisión de interfaz",
      markdown:
        "## Revisa esta interfaz\n\nEvalúa la accesibilidad de {{pantalla}}.\n\n- Jerarquía visual\n- Contraste y legibilidad\n- Navegación con teclado",
    },
  });
  await page.goto("/");
  await page.getByRole("button", { name: "Prompts", exact: true }).click();
  await expect(
    page
      .getByRole("button", { name: "Diseño", exact: true })
      .locator(".project-count"),
  ).toHaveText("1");
  await page.getByRole("button", { name: "Diseño", exact: true }).click();
  await page.getByRole("button", { name: /Revisión de interfaz/ }).click();
  await page
    .getByLabel("Contenido", { exact: true })
    .fill("Cambios sin guardar");
  page.once("dialog", (d) => d.accept());
  await page.getByRole("button", { name: "Preferencias", exact: true }).click();
  await page.getByLabel("URL base de la API").fill("http://127.0.0.1:1/v1");
  await page
    .getByRole("button", { name: "Probar conexión", exact: true })
    .click();
  await expect(page.getByRole("alert")).toBeVisible();
  await page
    .getByLabel("URL base de la API")
    .fill("http://127.0.0.1:18000/v1/");
  await page
    .getByRole("button", { name: "Probar conexión", exact: true })
    .click();
  await expect(page.getByRole("status")).toContainText("Conexión correcta");
  await page
    .getByRole("button", { name: "Guardar conexión", exact: true })
    .click();
  await expect(page.getByLabel("URL base de la API")).toHaveValue(
    "http://127.0.0.1:18000/v1",
  );
  await page.getByRole("button", { name: "Oscuro", exact: true }).click();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await page.reload();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await page.getByRole("button", { name: "Prompts", exact: true }).click();
  await page.getByRole("button", { name: "Diseño", exact: true }).click();
  await page.getByRole("button", { name: /Revisión de interfaz/ }).click();
  await expect(
    page.getByRole("heading", { name: "Revisión de interfaz", exact: true }),
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Nuevo proyecto", exact: true }),
  ).toBeEnabled();
  await expect(page.locator(".toast--entering,.toast--exiting")).toHaveCount(0);
  expect(
    (
      await new AxeBuilder({ page })
        .withTags(["wcag2a", "wcag2aa", "wcag21aa"])
        .analyze()
    ).violations,
  ).toEqual([]);
  await page.evaluate(() => {
    if (document.activeElement instanceof HTMLElement)
      document.activeElement.blur();
    window.scrollTo(0, 0);
  });
  await page.screenshot({
    path: `test-results/dark-${testInfo.project.name}.png`,
    fullPage: true,
  });
  await page.getByRole("button", { name: "Preferencias", exact: true }).click();
  await page.getByRole("button", { name: "Claro", exact: true }).click();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "light");
  await page.getByRole("button", { name: "Prompts", exact: true }).click();
  await page
    .getByRole("button", { name: "Nuevo proyecto", exact: true })
    .focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("dialog")).toBeVisible();
  await expect(page.locator(".toast--entering,.toast--exiting")).toHaveCount(0);
  expect(
    (
      await new AxeBuilder({ page })
        .withTags(["wcag2a", "wcag2aa", "wcag21aa"])
        .analyze()
    ).violations,
  ).toEqual([]);
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(
    page.getByRole("button", { name: "Nuevo proyecto", exact: true }),
  ).toBeFocused();
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= window.innerWidth,
    ),
  ).toBe(true);
});

test("failed writes preserve drafts and changing API resets the library", async ({
  page,
}) => {
  await page.goto("/");
  await page.getByRole("button", { name: "Prompts", exact: true }).click();
  await page
    .getByRole("button", { name: "Nuevo proyecto", exact: true })
    .click();
  await page
    .getByRole("dialog")
    .getByLabel("Nombre", { exact: true })
    .fill("Pruebas");
  await page.route(api, (route) =>
    route.request().method() === "POST"
      ? route.fulfill({
          status: 503,
          contentType: "application/json",
          body: JSON.stringify({
            error: { message: "Prompt storage unavailable" },
          }),
        })
      : route.continue(),
  );
  await page
    .getByRole("dialog")
    .getByRole("button", { name: "Guardar", exact: true })
    .click();
  const dialogToast = page.getByRole("dialog").getByRole("alert");
  await expect(dialogToast).toBeVisible();
  await expect(dialogToast).toHaveAttribute("data-state", "visible");
  const errorBox = (await dialogToast.boundingBox())!;
  const viewport = page.viewportSize()!;
  expect(
    Math.abs(errorBox.x + errorBox.width / 2 - viewport.width / 2),
  ).toBeLessThan(2);
  expect(errorBox.y).toBeLessThanOrEqual(40);
  await page.getByRole("button", { name: "Cerrar error", exact: true }).click();
  await expect(dialogToast).toHaveCount(0);
  await expect(
    page.getByRole("dialog").getByLabel("Nombre", { exact: true }),
  ).toHaveValue("Pruebas");
  await page.unroute(api);
  await page
    .getByRole("dialog")
    .getByRole("button", { name: "Guardar", exact: true })
    .click();
  await page.getByRole("button", { name: "Nuevo prompt", exact: true }).click();
  await page.getByLabel("Nombre del prompt", { exact: true }).fill("Mi prompt");
  await page
    .getByLabel("Contenido", { exact: true })
    .fill("Contenido que debe sobrevivir al error");
  await page.route(/\/prompts$/, (route) =>
    route.fulfill({
      status: 503,
      contentType: "application/json",
      body: JSON.stringify({
        error: {
          message: "Prompt storage unavailable",
          code: "prompt_storage_unavailable",
        },
      }),
    }),
  );
  await page.getByRole("button", { name: "Crear prompt", exact: true }).click();
  await expect(page.getByRole("alert")).toBeVisible();
  await expect(page.getByLabel("Contenido", { exact: true })).toHaveValue(
    "Contenido que debe sobrevivir al error",
  );
  await page.unroute(/\/prompts$/);
  await page.getByRole("button", { name: "Crear prompt", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: "Mi prompt", exact: true }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Preferencias", exact: true }).click();
  await page.route("**/alternative/v1/prompt-projects", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        projects: [{ id: "alternative", name: "Otra biblioteca" }],
      }),
    }),
  );
  await page
    .getByLabel("URL base de la API")
    .fill("http://127.0.0.1:18000/alternative/v1");
  await page
    .getByRole("button", { name: "Guardar conexión", exact: true })
    .click();
  await expect(page.getByRole("status")).toContainText("Conexión guardada");
  await page.getByRole("button", { name: "Prompts", exact: true }).click();
  await expect(
    page.getByRole("button", { name: "Otra biblioteca", exact: true }),
  ).toBeVisible();
  await expect(
    page.getByRole("heading", { name: "Mi prompt", exact: true }),
  ).toHaveCount(0);
  await page.reload();
  await page.getByRole("button", { name: "Prompts", exact: true }).click();
  await expect(
    page.getByRole("button", { name: "Otra biblioteca", exact: true }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Preferencias", exact: true }).click();
  await expect(page.locator(".toast--entering,.toast--exiting")).toHaveCount(0);
  expect(
    (
      await new AxeBuilder({ page })
        .withTags(["wcag2a", "wcag2aa", "wcag21aa"])
        .analyze()
    ).violations,
  ).toEqual([]);
  await page.route("**/invalid/v1/prompt-projects", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: '{"status":"ok"}',
    }),
  );
  await page
    .getByLabel("URL base de la API")
    .fill("http://127.0.0.1:18000/invalid/v1");
  await page
    .getByRole("button", { name: "Probar conexión", exact: true })
    .click();
  await expect(page.getByRole("alert")).toContainText(
    "biblioteca de proyectos compatible",
  );
  await page.emulateMedia({ reducedMotion: "reduce" });
  expect(
    await page
      .getByRole("alert")
      .evaluate((node) => getComputedStyle(node).animationName),
  ).toBe("none");
  await page.getByRole("button", { name: "Cerrar error", exact: true }).click();
  await expect(page.locator(".toast--error")).toHaveCount(0);
});
