import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const playwrightPkgPath = require.resolve("@playwright/test", {
  paths: [path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../../../apps/web")],
});
const { chromium } = require(playwrightPkgPath);

const HERE = path.dirname(fileURLToPath(import.meta.url));
const IMAGES_DIR = path.join(HERE, "images");
const MANIFEST_PATH = path.join(HERE, "manifest.jsonl");

const SAMPLES = [
  {
    id: "01_landing_desktop",
    viewport: { width: 1280, height: 720 },
    description: "SaaS landing page with navbar, hero CTA, divider, 2 cards, and footer",
    html: `
      <style>
        * { box-sizing: border-box; font-family: Arial, sans-serif; margin: 0; padding: 0; }
        body { background: #F7F7F5; color: #141517; width: 1280px; height: 720px; }
        .nav { background: #FFFFFF; border-bottom: 2px solid #D4D4CE; height: 64px; padding: 0 40px; display: flex; align-items: center; justify-content: space-between; }
        .brand { font-size: 20px; font-weight: 700; }
        .btn { background: #0F52BA; color: #FFFFFF; border: 2px solid #0B3D8C; padding: 10px 20px; border-radius: 6px; font-size: 14px; font-weight: 700; display: inline-block; }
        .hero { padding: 44px 40px 28px; }
        .hero h1 { font-size: 34px; margin-bottom: 12px; }
        .hero p { font-size: 16px; color: #5C6066; margin-bottom: 20px; max-width: 640px; }
        .divider { height: 2px; background: #D4D4CE; margin: 8px 40px 28px; }
        .grid { display: flex; gap: 24px; padding: 0 40px; }
        .card { flex: 1; background: #FFFFFF; border: 2px solid #D4D4CE; border-radius: 8px; padding: 24px; }
        .card h2 { font-size: 20px; margin-bottom: 8px; }
        .card p { font-size: 14px; color: #5C6066; }
        .footer { position: absolute; bottom: 0; left: 0; right: 0; height: 56px; background: #EAEAE4; border-top: 2px solid #D4D4CE; padding: 0 40px; display: flex; align-items: center; font-size: 13px; color: #5C6066; }
      </style>
      <header class="nav" data-role="Navbar">
        <span class="brand" data-text>FrameForge Workbench</span>
        <span class="btn" data-role="Button" data-text>Launch Console</span>
      </header>
      <section class="hero" data-role="Hero">
        <h1 data-text>Deterministic UI Reconstruction</h1>
        <p data-text>Convert product screenshots into validated layout observations and responsive React components.</p>
        <span class="btn" data-role="Button" data-text>Upload Screenshot</span>
      </section>
      <div class="divider" data-role="Divider"></div>
      <div class="grid">
        <article class="card" data-role="Card">
          <h2 data-text>OCR Extraction</h2>
          <p data-text>Preserves normalized bounding boxes and reading order across text blocks.</p>
        </article>
        <article class="card" data-role="Card">
          <h2 data-text>Layout Geometry</h2>
          <p data-text>Separates visual contour measurements from tentative semantic roles.</p>
        </article>
      </div>
      <footer class="footer" data-role="Footer">
        <span data-text>FrameForge Synthetic Reference License MIT</span>
      </footer>
    `,
  },
  {
    id: "02_auth_signin_desktop",
    viewport: { width: 1280, height: 720 },
    description: "Centered authentication card with two form inputs and primary submit button",
    html: `
      <style>
        * { box-sizing: border-box; font-family: Arial, sans-serif; margin: 0; padding: 0; }
        body { background: #F7F7F5; color: #141517; width: 1280px; height: 720px; display: flex; align-items: center; justify-content: center; }
        .card { width: 460px; background: #FFFFFF; border: 2px solid #C8C8C0; border-radius: 10px; padding: 36px; }
        h1 { font-size: 26px; margin-bottom: 10px; }
        .sub { font-size: 14px; color: #5C6066; margin-bottom: 24px; }
        .label { font-size: 13px; font-weight: 700; margin-bottom: 6px; display: block; }
        .input { width: 100%; height: 42px; background: #FFFFFF; border: 2px solid #B8B8B0; border-radius: 6px; padding: 10px 12px; font-size: 14px; color: #5C6066; margin-bottom: 16px; }
        .btn { width: 100%; height: 44px; background: #0F52BA; border: 2px solid #0B3D8C; color: #FFFFFF; border-radius: 6px; font-size: 15px; font-weight: 700; display: flex; align-items: center; justify-content: center; margin-top: 8px; }
      </style>
      <main class="card" data-role="Card">
        <h1 data-text>Sign in to FrameForge</h1>
        <p class="sub" data-text>Enter your workspace credentials to manage UI projects.</p>
        <span class="label" data-text>Work Email</span>
        <div class="input" data-role="Input" data-text>engineer@example.org</div>
        <span class="label" data-text>Access Password</span>
        <div class="input" data-role="Input" data-text>Enter passphrase</div>
        <div class="btn" data-role="Button" data-text>Continue Session</div>
      </main>
    `,
  },
  {
    id: "03_dashboard_metrics_desktop",
    viewport: { width: 1280, height: 720 },
    description: "Three-column KPI dashboard with navbar and status table container",
    html: `
      <style>
        * { box-sizing: border-box; font-family: Arial, sans-serif; margin: 0; padding: 0; }
        body { background: #F7F7F5; color: #141517; width: 1280px; height: 720px; }
        .nav { background: #FFFFFF; border-bottom: 2px solid #D4D4CE; height: 60px; padding: 0 36px; display: flex; align-items: center; justify-content: space-between; }
        .nav-title { font-size: 18px; font-weight: 700; }
        .badge { background: #E6F4EC; border: 2px solid #0E7C47; color: #0E7C47; border-radius: 6px; padding: 4px 12px; font-size: 12px; font-weight: 700; }
        .content { padding: 28px 36px; }
        .row { display: flex; gap: 20px; margin-bottom: 24px; }
        .kpi { flex: 1; background: #FFFFFF; border: 2px solid #C8C8C0; border-radius: 8px; padding: 20px; }
        .kpi-label { font-size: 13px; color: #5C6066; margin-bottom: 8px; }
        .kpi-val { font-size: 28px; font-weight: 700; }
        .panel { background: #FFFFFF; border: 2px solid #C8C8C0; border-radius: 8px; padding: 24px; height: 340px; }
        .panel h2 { font-size: 18px; margin-bottom: 14px; }
        .item { border-top: 1px solid #E2E2DD; padding: 14px 0; font-size: 14px; display: flex; justify-content: space-between; }
      </style>
      <header class="nav" data-role="Navbar">
        <span class="nav-title" data-text>Pipeline Telemetry</span>
        <span class="badge" data-role="Badge" data-text>Worker Healthy</span>
      </header>
      <main class="content">
        <div class="row">
          <div class="kpi" data-role="Card">
            <p class="kpi-label" data-text>Completed Jobs</p>
            <p class="kpi-val" data-text>128</p>
          </div>
          <div class="kpi" data-role="Card">
            <p class="kpi-label" data-text>Median Duration</p>
            <p class="kpi-val" data-text>640 ms</p>
          </div>
          <div class="kpi" data-role="Card">
            <p class="kpi-label" data-text>Schema Valid Rate</p>
            <p class="kpi-val" data-text>100%</p>
          </div>
        </div>
        <section class="panel" data-role="Section">
          <h2 data-text>Recent Evaluation Runs</h2>
          <div class="item"><span data-text>Landing Desktop Baseline</span><span data-text>Passed</span></div>
          <div class="item"><span data-text>Checkout Mobile Reference</span><span data-text>Passed</span></div>
          <div class="item"><span data-text>Account Settings Form</span><span data-text>Passed</span></div>
        </section>
      </main>
    `,
  },
  {
    id: "04_pricing_cards_desktop",
    viewport: { width: 1280, height: 720 },
    description: "Two-tier plan comparison cards with badges and action buttons",
    html: `
      <style>
        * { box-sizing: border-box; font-family: Arial, sans-serif; margin: 0; padding: 0; }
        body { background: #F7F7F5; color: #141517; width: 1280px; height: 720px; padding: 44px 80px; }
        h1 { font-size: 32px; margin-bottom: 8px; }
        .sub { font-size: 16px; color: #5C6066; margin-bottom: 32px; }
        .grid { display: flex; gap: 28px; }
        .card { flex: 1; background: #FFFFFF; border: 2px solid #C8C8C0; border-radius: 10px; padding: 28px; }
        .tier { font-size: 20px; font-weight: 700; margin-bottom: 10px; }
        .price { font-size: 36px; font-weight: 700; margin-bottom: 14px; }
        .desc { font-size: 14px; color: #5C6066; margin-bottom: 24px; line-height: 1.5; }
        .btn { display: inline-block; background: #0F52BA; border: 2px solid #0B3D8C; color: #FFFFFF; padding: 12px 24px; border-radius: 6px; font-size: 14px; font-weight: 700; }
      </style>
      <h1 data-text>Compute Deployment Tiers</h1>
      <p class="sub" data-text>Select predictable CPU worker sizing for screenshot analysis.</p>
      <div class="grid">
        <section class="card" data-role="Card">
          <h2 class="tier" data-text>Starter Single Node</h2>
          <p class="price" data-text>19 EUR</p>
          <p class="desc" data-text>Includes Postgres, Redis outbox worker, and S3 object storage integration.</p>
          <span class="btn" data-role="Button" data-text>Select Starter</span>
        </section>
        <section class="card" data-role="Card">
          <h2 class="tier" data-text>Dedicated Runner</h2>
          <p class="price" data-text>49 EUR</p>
          <p class="desc" data-text>Adds isolated container build runner capacity and automated Playwright verification.</p>
          <span class="btn" data-role="Button" data-text>Select Dedicated</span>
        </section>
      </div>
    `,
  },
  {
    id: "05_settings_form_desktop",
    viewport: { width: 1280, height: 720 },
    description: "Project configuration form with labeled inputs and save button",
    html: `
      <style>
        * { box-sizing: border-box; font-family: Arial, sans-serif; margin: 0; padding: 0; }
        body { background: #F7F7F5; color: #141517; width: 1280px; height: 720px; padding: 40px 120px; }
        .header { border-bottom: 2px solid #D4D4CE; padding-bottom: 16px; margin-bottom: 28px; }
        .header h1 { font-size: 26px; margin-bottom: 6px; }
        .header p { font-size: 14px; color: #5C6066; }
        .card { background: #FFFFFF; border: 2px solid #C8C8C0; border-radius: 8px; padding: 28px; max-width: 720px; }
        .label { font-size: 13px; font-weight: 700; display: block; margin-bottom: 6px; }
        .input { height: 42px; background: #FFFFFF; border: 2px solid #B8B8B0; border-radius: 6px; padding: 10px 12px; font-size: 14px; margin-bottom: 18px; }
        .btn { display: inline-block; background: #0F52BA; border: 2px solid #0B3D8C; color: #FFFFFF; padding: 10px 22px; border-radius: 6px; font-size: 14px; font-weight: 700; }
      </style>
      <div class="header">
        <h1 data-text>Project Settings</h1>
        <p data-text>Manage storage retention policy and target compiler profile.</p>
      </div>
      <section class="card" data-role="Card">
        <span class="label" data-text>Repository Name</span>
        <div class="input" data-role="Input" data-text>frameforge-checkout-ui</div>
        <span class="label" data-text>Output Target Framework</span>
        <div class="input" data-role="Input" data-text>react-tailwind-ts</div>
        <span class="btn" data-role="Button" data-text>Save Configuration</span>
      </section>
    `,
  },
  {
    id: "06_checkout_mobile",
    viewport: { width: 390, height: 844 },
    description: "Mobile responsive summary card, promo code input, and primary checkout button",
    html: `
      <style>
        * { box-sizing: border-box; font-family: Arial, sans-serif; margin: 0; padding: 0; }
        body { background: #F7F7F5; color: #141517; width: 390px; height: 844px; padding: 20px; }
        .nav { background: #FFFFFF; border: 2px solid #D4D4CE; border-radius: 8px; padding: 14px 16px; font-size: 17px; font-weight: 700; margin-bottom: 20px; }
        .card { background: #FFFFFF; border: 2px solid #C8C8C0; border-radius: 8px; padding: 20px; margin-bottom: 20px; }
        .card h2 { font-size: 18px; margin-bottom: 10px; }
        .card p { font-size: 14px; color: #5C6066; margin-bottom: 8px; }
        .label { font-size: 13px; font-weight: 700; display: block; margin-bottom: 6px; }
        .input { width: 100%; height: 42px; background: #FFFFFF; border: 2px solid #B8B8B0; border-radius: 6px; padding: 10px 12px; font-size: 14px; margin-bottom: 18px; }
        .btn { width: 100%; height: 46px; background: #0F52BA; border: 2px solid #0B3D8C; color: #FFFFFF; border-radius: 6px; font-size: 15px; font-weight: 700; display: flex; align-items: center; justify-content: center; }
        .footer { margin-top: 28px; padding: 14px; background: #EAEAE4; border: 2px solid #D4D4CE; border-radius: 8px; font-size: 12px; color: #5C6066; text-align: center; }
      </style>
      <header class="nav" data-role="Navbar">
        <span data-text>Order Review</span>
      </header>
      <section class="card" data-role="Card">
        <h2 data-text>Workspace Annual Plan</h2>
        <p data-text>Includes 500 image reconstructions per month.</p>
        <p data-text>Total due today: 180 EUR</p>
      </section>
      <span class="label" data-text>Voucher Code</span>
      <div class="input" data-role="Input" data-text>SPRING2026</div>
      <div class="btn" data-role="Button" data-text>Confirm Order</div>
      <footer class="footer" data-role="Footer">
        <span data-text>Encrypted Session Verified</span>
      </footer>
    `,
  },
];

async function main() {
  fs.mkdirSync(IMAGES_DIR, { recursive: true });
  const browser = await chromium.launch();
  const lines = [];

  try {
    for (const sample of SAMPLES) {
      const page = await browser.newPage({ viewport: sample.viewport });
      await page.setContent(`<!doctype html><html><body>${sample.html}</body></html>`, {
        waitUntil: "load",
      });

      const imageRelPath = `images/${sample.id}.png`;
      await page.screenshot({ path: path.join(HERE, imageRelPath) });

      const groundTruth = await page.evaluate(({ vw, vh }) => {
        const textNodes = Array.from(document.querySelectorAll("[data-text]")).map((el, i) => {
          const r = el.getBoundingClientRect();
          return {
            order: i + 1,
            text: (el.textContent || "").trim(),
            bbox: {
              x: Number((r.x / vw).toFixed(4)),
              y: Number((r.y / vh).toFixed(4)),
              w: Number((r.width / vw).toFixed(4)),
              h: Number((r.height / vh).toFixed(4)),
            },
          };
        });
        const regionNodes = Array.from(document.querySelectorAll("[data-role]")).map((el, i) => {
          const r = el.getBoundingClientRect();
          return {
            id: `gt-${i + 1}`,
            role: el.getAttribute("data-role"),
            bbox: {
              x: Number((r.x / vw).toFixed(4)),
              y: Number((r.y / vh).toFixed(4)),
              w: Number((r.width / vw).toFixed(4)),
              h: Number((r.height / vh).toFixed(4)),
            },
          };
        });
        return { textNodes, regionNodes };
      }, { vw: sample.viewport.width, vh: sample.viewport.height });

      lines.push(
        JSON.stringify({
          id: sample.id,
          image_path: imageRelPath,
          width: sample.viewport.width,
          height: sample.viewport.height,
          description: sample.description,
          license: "MIT (FrameForge AI project-owned synthetic reference)",
          ground_truth_texts: groundTruth.textNodes,
          ground_truth_regions: groundTruth.regionNodes,
        }),
      );
      await page.close();
    }
  } finally {
    await browser.close();
  }

  fs.writeFileSync(MANIFEST_PATH, `${lines.join("\n")}\n`, "utf-8");
  console.log(`Generated ${lines.length} benchmark samples in ${HERE}`);
}

await main();
