import { expect, test } from "@playwright/test";

test.describe("FrameForge Security & Smoke Checks @smoke", () => {
  test("serves public auth routes with security headers and enforces auth redirect", async ({
    page,
    request,
  }) => {
    const homeRes = await request.get("/");
    expect(homeRes.status()).toBe(200);
    expect(homeRes.headers()["x-content-type-options"]).toBe("nosniff");
    expect(homeRes.headers()["x-frame-options"]).toBe("DENY");

    await page.goto("/");
    await expect(
      page.getByRole("heading", {
        name: "Reconstruct responsive React pages from UI screenshots",
      }),
    ).toBeVisible();

    await page.goto("/sign-in");
    await expect(page.getByLabel(/email/i)).toBeVisible();

    await page.goto("/evaluations");
    await expect(page).toHaveURL(/\/sign-in/);
  });
});

