import fs from "node:fs";
import path from "node:path";

const THEMES = new Set(["default", "base", "dark", "forest", "neutral"]);
const LOOKS = new Set(["classic", "handDrawn"]);
const BASE_HTML =
  '<!doctype html><html><head><meta charset="utf-8"><style>html,body{margin:0;padding:0;}#host{display:inline-block;line-height:0;}#host>svg{display:block;}</style></head><body><div id="host"></div></body></html>';

export function mermaidBundlePath(root) {
  return path.join(root, "node_modules", "mermaid", "dist", "mermaid.min.js");
}

function normalizeScale(raw) {
  if (raw === undefined || raw === null || raw === "") return 1;
  const value = Number(raw);
  if (!Number.isFinite(value) || value < 1 || value > 4) {
    throw new Error("scale must be a number between 1 and 4");
  }
  return value;
}

function normalizeLook(raw) {
  if (raw === undefined || raw === null || raw === "") return "classic";
  const value = String(raw).trim();
  if (!LOOKS.has(value)) {
    throw new Error(`look must be one of ${[...LOOKS].join(", ")}`);
  }
  return value;
}

async function getWarmMermaidPage(pool, bundlePath, scale) {
  const existing = pool.mermaidPage;
  if (existing && !existing.page.isClosed() && existing.scale === scale) {
    pool.touch();
    return existing.page;
  }
  if (existing) {
    await existing.page.close().catch(() => {});
    pool.mermaidPage = null;
  }
  const page = await pool.newPage({ width: 1400, height: 900, scale });
  await page.setContent(BASE_HTML);
  await page.addScriptTag({ path: bundlePath });
  pool.mermaidPage = { page, scale };
  return page;
}

export async function renderMermaid(pool, root, payload) {
  const theme = String(payload.theme || "default").trim();
  if (!THEMES.has(theme)) {
    return { ok: false, message: `theme must be one of ${[...THEMES].join(", ")}` };
  }
  let scale;
  let look;
  try {
    scale = normalizeScale(payload.scale);
    look = normalizeLook(payload.look);
  } catch (error) {
    return { ok: false, message: error.message || String(error) };
  }
  const htmlLabels = payload.html_labels === undefined || payload.html_labels === null
    ? undefined
    : Boolean(payload.html_labels);
  const draw = payload.action !== "compile";
  const format = payload.format || "svg";
  const pageScale = draw && format === "png" ? scale : 1;
  const background = String(payload.background || "white").trim();

  const page = await getWarmMermaidPage(pool, mermaidBundlePath(root), pageScale);

  const validBg = await page.evaluate((value) => CSS.supports("background-color", value), background);
  if (!validBg) {
    return { ok: false, message: "background must be a valid CSS color" };
  }

  await page.setViewportSize({ width: 1400, height: 900 });
  const renderId = `diagram_mcp_graph_${Date.now()}_${Math.floor(Math.random() * 100000)}`;

  const meta = await page.evaluate(
    async ({ code, shouldDraw, chosenTheme, chosenLook, chosenHtmlLabels, chosenBg, id }) => {
      function pack(error) {
        const hash = error && typeof error === "object" ? error.hash || null : null;
        const loc = hash && hash.loc ? hash.loc : null;
        let expected = null;
        if (hash && Array.isArray(hash.expected)) {
          expected = hash.expected.map((item) => String(item)).slice(0, 12);
        }
        return {
          ok: false,
          message: error && (error.str || error.message) ? String(error.str || error.message) : String(error),
          line: loc && Number.isFinite(loc.first_line) ? loc.first_line : null,
          column: loc && Number.isFinite(loc.first_column) ? loc.first_column : null,
          hashLine: hash && Number.isFinite(hash.line) ? hash.line : null,
          token: hash && hash.token != null ? String(hash.token) : null,
          expected,
        };
      }
      try {
        document.body.style.backgroundColor = chosenBg;
        document.documentElement.style.backgroundColor = chosenBg;
        const host = document.getElementById("host");
        host.innerHTML = "";
        const config = {
          startOnLoad: false,
          securityLevel: "strict",
          theme: chosenTheme,
          look: chosenLook,
        };
        if (chosenHtmlLabels !== undefined) {
          config.htmlLabels = chosenHtmlLabels;
          config.flowchart = { htmlLabels: chosenHtmlLabels };
        }
        window.mermaid.initialize(config);
        await window.mermaid.parse(code);
        const type = window.mermaid.detectType ? window.mermaid.detectType(code) : null;
        if (!shouldDraw) return { ok: true, type };
        const rendered = await window.mermaid.render(id, code);
        host.innerHTML = rendered.svg;
        return { ok: true, type, svg: rendered.svg };
      } catch (error) {
        return pack(error);
      }
    },
    {
      code: String(payload.source || ""),
      shouldDraw: draw,
      chosenTheme: theme,
      chosenLook: look,
      chosenHtmlLabels: htmlLabels,
      chosenBg: background,
      id: renderId,
    },
  );

  if (!meta.ok) return meta;
  if (!draw) return { ok: true, type: meta.type || null };

  const out = path.resolve(String(payload.output));
  fs.mkdirSync(path.dirname(out), { recursive: true });

  if (format === "png") {
    const size = await page.evaluate(() => {
      const svg = document.querySelector("#host > svg");
      if (!svg) return null;
      const vb = svg.viewBox && svg.viewBox.baseVal;
      let width = vb && vb.width > 0 ? vb.width : 0;
      let height = vb && vb.height > 0 ? vb.height : 0;
      if (!width || !height) {
        const rawW = svg.getAttribute("width") || "";
        const rawH = svg.getAttribute("height") || "";
        const attrW = parseFloat(rawW);
        const attrH = parseFloat(rawH);
        if (!width && Number.isFinite(attrW) && attrW > 0 && !rawW.includes("%")) {
          width = attrW;
        }
        if (!height && Number.isFinite(attrH) && attrH > 0 && !rawH.includes("%")) {
          height = attrH;
        }
      }
      if (!width || !height) {
        const rect = svg.getBoundingClientRect();
        width = width || rect.width;
        height = height || rect.height;
      }
      if (!(width > 0 && height > 0)) return null;
      const ceilW = Math.ceil(width);
      const ceilH = Math.ceil(height);
      svg.style.maxWidth = "none";
      svg.style.width = `${ceilW}px`;
      svg.style.height = `${ceilH}px`;
      svg.setAttribute("width", String(ceilW));
      svg.setAttribute("height", String(ceilH));
      return { width: ceilW, height: ceilH };
    });
    if (!size || size.width < 1 || size.height < 1) {
      throw new Error("mermaid produced an empty canvas");
    }
    await page.setViewportSize({
      width: Math.max(64, size.width),
      height: Math.max(64, size.height),
    });
    const svgBox = await page.locator("#host > svg").boundingBox();
    if (!svgBox || svgBox.width < 1 || svgBox.height < 1) {
      throw new Error("mermaid produced an empty canvas");
    }
    await page.screenshot({
      path: out,
      type: "png",
      clip: svgBox,
      omitBackground: background.toLowerCase() === "transparent",
    });
  } else {
    fs.writeFileSync(out, meta.svg, "utf8");
  }

  return {
    ok: true,
    type: meta.type || null,
    output: out,
    bytes: fs.statSync(out).size,
  };
}
