import fs from "node:fs";
import path from "node:path";
import { expect, test } from "@playwright/test";

const SCREENSHOT_DIR = process.env.PLAYWRIGHT_SCREENSHOT_DIR;
const SAMPLE_SCREENSHOT_PATH = path.resolve(
  __dirname,
  "../../../../evals/datasets/phase5_ui_baseline/images/02_auth_signin_desktop.png",
);

async function saveScreenshot(
  page: import("@playwright/test").Page,
  name: string,
) {
  if (!SCREENSHOT_DIR) return;
  fs.mkdirSync(SCREENSHOT_DIR, { recursive: true });
  await page.screenshot({
    path: path.join(SCREENSHOT_DIR, name),
    fullPage: true,
  });
}

test.describe("FrameForge Phase 5 Vision Engine E2E", () => {
  test("uploads screenshot to MinIO, runs real PaddleOCR + OpenCV worker, and renders observations", async ({
    page,
  }) => {
    test.setTimeout(120_000);
    const consoleErrors: string[] = [];
    page.on("console", (msg) => {
      if (msg.type() === "error") {
        consoleErrors.push(msg.text());
      }
    });

    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/");

    await expect(
      page.getByRole("heading", {
        name: "Reconstruct responsive React pages from UI screenshots",
      }),
    ).toBeVisible();

    // Register fresh Better Auth user
    await page.getByRole("link", { name: "Create account" }).first().click();
    await expect(page).toHaveURL(/\/sign-up$/);

    const uniqueSuffix = `${Date.now()}-${Math.floor(Math.random() * 10000)}`;
    const email = `pw5-${uniqueSuffix}@example.com`;

    await page.getByLabel("Name").fill("Vision Reviewer");
    await page.getByLabel("Email").fill(email);
    await page.getByLabel("Password").fill("Password123!");
    await page.getByRole("button", { name: "Create account" }).click();

    await expect(page).toHaveURL(/\/$/, { timeout: 15_000 });
    await expect(
      page.getByRole("heading", { name: "No projects created yet" }),
    ).toBeVisible();

    // Create a project and navigate to its workbench
    await page.getByLabel("Project name").fill("Vision Baseline Sign-In");
    await page
      .getByLabel(/Notes/i)
      .fill("Phase 5 live PaddleOCR and OpenCV geometry verification");
    await page.getByRole("button", { name: "Create project" }).click();

    await expect(page).toHaveURL(/\/projects\/[0-9a-f-]+$/, {
      timeout: 15_000,
    });
    await expect(
      page.getByText("Phase 5 Vision Engine Baseline Active"),
    ).toBeVisible();

    // Reject SVG upload cleanly
    const fileInput = page.locator("#screenshot-file-input");
    await fileInput.setInputFiles({
      name: "vector.svg",
      mimeType: "image/svg+xml",
      buffer: Buffer.from('<svg xmlns="http://www.w3.org/2000/svg"></svg>'),
    });
    await expect(
      page.getByRole("region", { name: "Screenshot intake" }).getByRole("alert"),
    ).toContainText("Upload rejected");

    // Upload real reference UI screenshot (02_auth_signin_desktop.png)
    const sampleBytes = fs.readFileSync(SAMPLE_SCREENSHOT_PATH);
    await fileInput.setInputFiles({
      name: "02_auth_signin_desktop.png",
      mimeType: "image/png",
      buffer: sampleBytes,
    });

    await expect(page.getByText("02_auth_signin_desktop.png")).toBeVisible();
    await page
      .getByRole("button", { name: "Upload & analyze screenshot" })
      .click();

    // Wait for worker + PaddleOCR + OpenCV pipeline completion
    await expect(page.getByText("completed · 100%")).toBeVisible({
      timeout: 90_000,
    });
    await expect(page.getByText(/Raw key: uploads\//)).toBeVisible();
    await expect(page.getByText(/Normalized key: normalized\//)).toBeVisible();
    await expect(page.getByText(/SHA-256: [0-9a-f]{64}/)).toBeVisible();
    await expect(page.getByRole("button", { name: "Hide boxes" })).toBeVisible();
    await saveScreenshot(page, "phase5-workbench-preview.png");

    // Keyboard navigate to Vision observations tab and inspect real OCR + heuristic candidates
    const previewTab = page.getByRole("tab", { name: "Screenshot preview" });
    await previewTab.focus();
    await page.keyboard.press("ArrowRight");
    await expect(
      page.getByRole("tab", { name: "Vision observations" }),
    ).toHaveAttribute("aria-selected", "true");

    await expect(page.getByText(/OCR observations \(paddleocr\)/)).toBeVisible();
    await expect(page.getByText(/Sign in to FrameForge/i)).toBeVisible();
    await expect(
      page.getByText(
        "Semantic role candidates (heuristic, separate from raw observations)",
      ),
    ).toBeVisible();
    await expect(page.getByText(/ocr_geometry_heuristic_v1/)).toBeVisible();
    await expect(
      page.getByText(/Recorded runtime & package versions/),
    ).toBeVisible();
    await saveScreenshot(page, "phase5-workbench-observations.png");

    // Reload to prove persisted PostgreSQL analysis & MinIO normalized asset survive reload
    await page.reload();
    await expect(page.getByText("completed · 100%")).toBeVisible({
      timeout: 15_000,
    });
    await expect(
      page.getByRole("img", { name: /Normalized screenshot/ }),
    ).toBeVisible();

    // Verify responsive mobile layout without horizontal overflow
    await page.setViewportSize({ width: 390, height: 844 });
    const hasHorizontalOverflow = await page.evaluate(
      () => document.documentElement.scrollWidth > window.innerWidth,
    );
    expect(hasHorizontalOverflow).toBe(false);

    // Return to project list and delete project cleanly
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.getByRole("link", { name: "All projects" }).click();
    await expect(page).toHaveURL(/\/$/);

    await page
      .getByRole("button", { name: "Delete project Vision Baseline Sign-In" })
      .click();
    await page.getByRole("button", { name: "Confirm" }).click();
    await expect(
      page.getByRole("heading", { name: "No projects created yet" }),
    ).toBeVisible();

    expect(consoleErrors).toEqual([]);
  });
});
