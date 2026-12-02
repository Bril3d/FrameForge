import fs from "node:fs";
import path from "node:path";
import zlib from "node:zlib";
import { expect, test } from "@playwright/test";

const SCREENSHOT_DIR = process.env.PLAYWRIGHT_SCREENSHOT_DIR;

function crc32(buf: Buffer): number {
  let crc = 0xffffffff;
  for (const byte of buf) {
    crc ^= byte;
    for (let i = 0; i < 8; i++) {
      crc = (crc >>> 1) ^ (crc & 1 ? 0xedb88320 : 0);
    }
  }
  return (crc ^ 0xffffffff) >>> 0;
}

function makeChunk(type: string, data: Buffer): Buffer {
  const typeBuf = Buffer.from(type, "ascii");
  const lenBuf = Buffer.alloc(4);
  lenBuf.writeUInt32BE(data.length, 0);
  const crcBuf = Buffer.alloc(4);
  crcBuf.writeUInt32BE(crc32(Buffer.concat([typeBuf, data])), 0);
  return Buffer.concat([lenBuf, typeBuf, data, crcBuf]);
}

function createSolidPng(width: number, height: number): Buffer {
  const signature = Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]);
  const ihdr = Buffer.alloc(13);
  ihdr.writeUInt32BE(width, 0);
  ihdr.writeUInt32BE(height, 4);
  ihdr[8] = 8; // bit depth
  ihdr[9] = 2; // RGB
  ihdr[10] = 0;
  ihdr[11] = 0;
  ihdr[12] = 0;

  const rowSize = 1 + width * 3;
  const raw = Buffer.alloc(rowSize * height);
  for (let y = 0; y < height; y++) {
    const rowStart = y * rowSize;
    raw[rowStart] = 0;
    for (let x = 0; x < width; x++) {
      const px = rowStart + 1 + x * 3;
      raw[px] = 20;
      raw[px + 1] = 82;
      raw[px + 2] = 186;
    }
  }
  const idat = zlib.deflateSync(raw);
  return Buffer.concat([
    signature,
    makeChunk("IHDR", ihdr),
    makeChunk("IDAT", idat),
    makeChunk("IEND", Buffer.alloc(0)),
  ]);
}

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

test.describe("FrameForge Phase 3 dashboard & screenshot intake", () => {
  test("authenticates, manages projects, validates uploads, and inspects mocked analysis", async ({
    page,
  }) => {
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
    await saveScreenshot(page, "01-landing-signed-out.png");

    // Register fresh Better Auth user
    await page.getByRole("link", { name: "Create account" }).first().click();
    await expect(page).toHaveURL(/\/sign-up$/);

    const uniqueSuffix = `${Date.now()}-${Math.floor(Math.random() * 10000)}`;
    const email = `pw-${uniqueSuffix}@example.com`;

    await page.getByLabel("Name").fill("Playwright Reviewer");
    await page.getByLabel("Email").fill(email);
    await page.getByLabel("Password").fill("Password123!");
    await page.getByRole("button", { name: "Create account" }).click();

    await expect(page).toHaveURL(/\/$/);
    await expect(
      page.getByRole("heading", { name: "Projects", exact: true }),
    ).toBeVisible();
    await expect(
      page.getByRole("heading", { name: "No projects created yet" }),
    ).toBeVisible();
    await saveScreenshot(page, "02-projects-empty.png");

    // Create a project and navigate to its workbench
    await page.getByLabel("Project name").fill("Checkout Flow Desktop");
    await page
      .getByLabel(/Notes/i)
      .fill("Desktop reference capture for Phase 3 QA");
    await page.getByRole("button", { name: "Create project" }).click();

    await expect(page).toHaveURL(/\/projects\/[0-9a-f-]+$/);
    await expect(
      page.getByRole("heading", { name: "Checkout Flow Desktop" }),
    ).toBeVisible();
    await expect(
      page.getByText("Phase 3 Mock Boundary Active"),
    ).toBeVisible();

    // Reject SVG upload with clear accessible error
    const fileInput = page.locator("#screenshot-file-input");
    await fileInput.setInputFiles({
      name: "vector-logo.svg",
      mimeType: "image/svg+xml",
      buffer: Buffer.from('<svg xmlns="http://www.w3.org/2000/svg"></svg>'),
    });
    await expect(
      page.getByRole("region", { name: "Screenshot intake" }).getByRole("alert"),
    ).toContainText("Upload rejected");
    await saveScreenshot(page, "03-workbench-invalid-svg.png");

    // Upload a valid PNG screenshot
    await fileInput.setInputFiles({
      name: "checkout-desktop.png",
      mimeType: "image/png",
      buffer: createSolidPng(1280, 720),
    });

    await expect(page.getByText("checkout-desktop.png")).toBeVisible();
    await expect(page.getByText(/1280×720px/)).toBeVisible();
    await expect(
      page.getByRole("img", {
        name: "Uploaded UI screenshot checkout-desktop.png",
      }),
    ).toBeVisible();

    // Simulate a pipeline failure first and verify retry recovery
    await page.getByLabel("Simulate stage failure (error-state check)").check();
    await page.getByRole("button", { name: "Run mocked analysis" }).click();
    await expect(page.getByText("MOCK_OCR_TIMEOUT")).toBeVisible({
      timeout: 10_000,
    });

    await page.getByRole("button", { name: "Retry without failure" }).click();
    await expect(page.getByText("completed · 100%")).toBeVisible({
      timeout: 10_000,
    });
    await saveScreenshot(page, "04-workbench-preview-regions.png");

    // Keyboard navigate to Analysis observations tab
    const previewTab = page.getByRole("tab", { name: "Screenshot preview" });
    await previewTab.focus();
    await page.keyboard.press("ArrowRight");
    await expect(
      page.getByRole("tab", { name: "Analysis observations (mocked)" }),
    ).toHaveAttribute("aria-selected", "true");
    await expect(
      page.getByText("Detected UI region candidates (mocked)"),
    ).toBeVisible();
    await expect(
      page.getByText("OCR reading-order blocks (mocked)"),
    ).toBeVisible();
    await saveScreenshot(page, "05-workbench-observations.png");

    // Verify responsive mobile layout without horizontal overflow
    await page.setViewportSize({ width: 390, height: 844 });
    const hasHorizontalOverflow = await page.evaluate(
      () => document.documentElement.scrollWidth > window.innerWidth,
    );
    expect(hasHorizontalOverflow).toBe(false);
    await saveScreenshot(page, "06-workbench-mobile.png");

    // Return to project list, verify persisted project, then delete it
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.getByRole("link", { name: "All projects" }).click();
    await expect(page).toHaveURL(/\/$/);
    await expect(
      page.getByRole("link", { name: "Checkout Flow Desktop" }),
    ).toBeVisible();
    await saveScreenshot(page, "07-projects-list.png");

    await page
      .getByRole("button", { name: "Delete project Checkout Flow Desktop" })
      .click();
    await page.getByRole("button", { name: "Confirm" }).click();
    await expect(
      page.getByRole("heading", { name: "No projects created yet" }),
    ).toBeVisible();

    expect(consoleErrors).toEqual([]);
  });
});
