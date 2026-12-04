import fs from "node:fs";
import { chromium } from "playwright";

const DEFAULT_IDLE_MS = 120_000;

function parseIdleMs() {
  const raw = Number(process.env.DIAGRAM_MCP_BROWSER_IDLE_MS);
  if (Number.isFinite(raw) && raw > 0) return raw;
  return DEFAULT_IDLE_MS;
}

export function chromiumStatus() {
  try {
    const execPath = chromium.executablePath();
    const available = Boolean(execPath && fs.existsSync(execPath));
    return { chromium: available, chromiumPath: available ? execPath : null };
  } catch {
    return { chromium: false, chromiumPath: null };
  }
}

export class BrowserPool {
  constructor() {
    this.browser = null;
    this.launching = null;
    this.idleTimer = null;
    this.idleMs = parseIdleMs();
    this.mermaidPage = null;
  }

  touch() {
    if (this.idleTimer) {
      clearTimeout(this.idleTimer);
      this.idleTimer = null;
    }
    this.idleTimer = setTimeout(() => {
      this.close().catch(() => {});
    }, this.idleMs);
    if (typeof this.idleTimer.unref === "function") {
      this.idleTimer.unref();
    }
  }

  async acquire() {
    this.touch();
    if (this.browser && this.browser.isConnected()) {
      return this.browser;
    }
    if (this.launching) {
      return this.launching;
    }
    this.launching = chromium
      .launch({
        headless: true,
        args: ["--no-sandbox", "--disable-dev-shm-usage"],
      })
      .then((browser) => {
        this.browser = browser;
        this.launching = null;
        browser.on("disconnected", () => {
          if (this.browser === browser) {
            this.browser = null;
            this.mermaidPage = null;
          }
        });
        return browser;
      })
      .catch((err) => {
        this.launching = null;
        throw err;
      });
    return this.launching;
  }

  async newPage({ width = 1400, height = 900, scale = 1 } = {}) {
    const browser = await this.acquire();
    return browser.newPage({
      viewport: { width, height },
      deviceScaleFactor: scale,
    });
  }

  async close() {
    if (this.idleTimer) {
      clearTimeout(this.idleTimer);
      this.idleTimer = null;
    }
    this.mermaidPage = null;
    const browser = this.browser;
    this.browser = null;
    if (browser) {
      try {
        await browser.close();
      } catch {
        // Ignore close errors during shutdown.
      }
    }
  }
}

export async function renderSvgToPng(pool, svg, output, width, height, { scale = 1, background = "#ffffff" } = {}) {
  const safeScale = Number.isFinite(Number(scale)) && Number(scale) >= 1 && Number(scale) <= 4 ? Number(scale) : 1;
  const bg = String(background || "#ffffff").trim();
  const omitBackground = bg.toLowerCase() === "transparent";
  const page = await pool.newPage({
    width: Math.max(64, Math.ceil(width)),
    height: Math.max(64, Math.ceil(height)),
    scale: safeScale,
  });
  try {
    await page.setContent(
      `<!doctype html><html><head><meta charset="utf-8"><style>html,body{margin:0;padding:0;}svg{display:block;}</style></head><body>${svg}</body></html>`,
    );
    if (!omitBackground) {
      const valid = await page.evaluate((value) => CSS.supports("background-color", value), bg);
      if (!valid) {
        throw new Error("background must be a valid CSS color");
      }
      await page.evaluate((value) => {
        document.body.style.backgroundColor = value;
        document.documentElement.style.backgroundColor = value;
      }, bg);
    }
    const box = await page.locator("svg").boundingBox();
    await page.screenshot({
      path: output,
      type: "png",
      clip: box || undefined,
      omitBackground,
    });
  } finally {
    await page.close().catch(() => {});
  }
}
