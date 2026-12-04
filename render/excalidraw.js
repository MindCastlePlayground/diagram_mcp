import fs from "node:fs";
import path from "node:path";
import { JSDOM } from "jsdom";
import rough from "roughjs";

import { renderSvgToPng } from "./browser.js";

const NS = "http://www.w3.org/2000/svg";
const FONT_STACK = '"Virgil", "Segoe UI", "PingFang SC", "Noto Sans CJK SC", "Microsoft YaHei", sans-serif';

function num(value, fallback) {
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed : fallback;
}

function elementsOf(scene) {
  if (Array.isArray(scene)) return { elements: scene, warnings: [], appState: {} };
  if (scene && Array.isArray(scene.elements)) {
    return { elements: scene.elements, warnings: [], appState: scene.appState || {} };
  }
  if (scene && Array.isArray(scene.nodes)) return { ...graph(scene), appState: scene.appState || {} };
  throw new Error("scene must be an elements array, an Excalidraw document, or {nodes, edges}");
}

function anchorPair(from, to) {
  const fcx = from.x + from.w / 2;
  const fcy = from.y + from.h / 2;
  const tcx = to.x + to.w / 2;
  const tcy = to.y + to.h / 2;
  const dx = tcx - fcx;
  const dy = tcy - fcy;

  if (Math.abs(dx) >= Math.abs(dy)) {
    if (dx >= 0) {
      return { x1: from.x + from.w, y1: fcy, x2: to.x, y2: tcy };
    }
    return { x1: from.x, y1: fcy, x2: to.x + to.w, y2: tcy };
  }
  if (dy >= 0) {
    return { x1: fcx, y1: from.y + from.h, x2: tcx, y2: to.y };
  }
  return { x1: fcx, y1: from.y, x2: tcx, y2: to.y + to.h };
}

function graph(scene) {
  const warnings = [];
  const nodes = scene.nodes;
  const edges = Array.isArray(scene.edges) ? scene.edges : [];
  const cols = Math.max(1, num(scene.columns, 3));
  const cellW = 240;
  const cellH = 170;
  const nodeW = 180;
  const nodeH = 80;
  const pos = new Map();
  const elements = [];

  nodes.forEach((node, index) => {
    const col = index % cols;
    const row = Math.floor(index / cols);
    const x = num(node.x, 40 + col * cellW);
    const y = num(node.y, 40 + row * cellH);
    const w = Math.max(1, num(node.width, nodeW));
    const h = Math.max(1, num(node.height, nodeH));
    const id = node.id != null ? String(node.id) : `n${index}`;
    pos.set(id, { x, y, w, h });
    elements.push({
      id,
      type: node.shape || "rectangle",
      x,
      y,
      width: w,
      height: h,
      strokeColor: node.strokeColor || "#1e1e1e",
      backgroundColor: node.backgroundColor || "#fff8e7",
      fillStyle: node.fillStyle || "hachure",
      strokeStyle: node.strokeStyle || "solid",
      roundness: node.roundness,
      roughness: node.roughness ?? 1,
      seed: index + 1,
      strokeWidth: node.strokeWidth ?? 1.5,
      label: node.label || node.text || id,
    });
  });

  edges.forEach((edge, index) => {
    const from = pos.get(String(edge.from));
    const to = pos.get(String(edge.to));
    if (!from || !to) {
      warnings.push(`edge ${edge.from} -> ${edge.to} was skipped because a node is missing`);
      return;
    }
    const { x1, y1, x2, y2 } = anchorPair(from, to);
    elements.push({
      type: "arrow",
      x: x1,
      y: y1,
      points: [
        [0, 0],
        [x2 - x1, y2 - y1],
      ],
      strokeColor: edge.strokeColor || "#1e1e1e",
      strokeStyle: edge.strokeStyle || "solid",
      roughness: edge.roughness ?? 1,
      seed: 1000 + index,
      strokeWidth: edge.strokeWidth ?? 1.5,
      label: edge.label || "",
    });
  });

  return { elements, warnings };
}

function optionsOf(el) {
  const fill = el.backgroundColor && el.backgroundColor !== "transparent" ? el.backgroundColor : undefined;
  const opts = {
    stroke: el.strokeColor || "#1e1e1e",
    fill,
    fillStyle: el.fillStyle || "hachure",
    roughness: num(el.roughness, 1),
    seed: num(el.seed, 1),
    strokeWidth: num(el.strokeWidth, 1.5),
  };
  if (el.strokeStyle === "dashed") {
    opts.strokeLineDash = [8, 6];
  } else if (el.strokeStyle === "dotted") {
    opts.strokeLineDash = [2, 5];
  }
  return opts;
}

function textOf(el) {
  return el.label || el.text || el.originalText || el.rawText || "";
}

function addText(document, container, x, y, value, size, color, align = "center") {
  const raw = String(value || "");
  if (!raw) return;
  const fontSize = num(size, 16);
  const lineHeight = fontSize * 1.3;
  const lines = raw.split(/\r?\n/);
  const node = document.createElementNS(NS, "text");
  const anchor = align === "left" ? "start" : align === "right" ? "end" : "middle";
  node.setAttribute("x", String(x));
  node.setAttribute("text-anchor", anchor);
  node.setAttribute("dominant-baseline", "middle");
  node.setAttribute("font-family", FONT_STACK);
  node.setAttribute("font-size", String(fontSize));
  node.setAttribute("fill", color || "#1e1e1e");

  if (lines.length === 1) {
    node.setAttribute("y", String(y));
    node.textContent = lines[0];
  } else {
    const startY = y - ((lines.length - 1) * lineHeight) / 2;
    node.setAttribute("y", String(startY));
    lines.forEach((line, idx) => {
      const tspan = document.createElementNS(NS, "tspan");
      tspan.setAttribute("x", String(x));
      if (idx > 0) {
        tspan.setAttribute("dy", String(lineHeight));
      }
      tspan.textContent = line || " ";
      node.appendChild(tspan);
    });
  }
  container.appendChild(node);
}

function arrowHead(document, container, x1, y1, x2, y2, color) {
  const angle = Math.atan2(y2 - y1, x2 - x1);
  const size = 12;
  const left = [x2 + Math.cos(angle + Math.PI * 0.82) * size, y2 + Math.sin(angle + Math.PI * 0.82) * size];
  const right = [x2 + Math.cos(angle - Math.PI * 0.82) * size, y2 + Math.sin(angle - Math.PI * 0.82) * size];
  const poly = document.createElementNS(NS, "polygon");
  poly.setAttribute("points", `${x2},${y2} ${left[0]},${left[1]} ${right[0]},${right[1]}`);
  poly.setAttribute("fill", color || "#1e1e1e");
  container.appendChild(poly);
}

function roundedRectPath(x, y, w, h, r) {
  const radius = Math.min(r, w / 2, h / 2);
  return [
    `M ${x + radius} ${y}`,
    `L ${x + w - radius} ${y}`,
    `Q ${x + w} ${y} ${x + w} ${y + radius}`,
    `L ${x + w} ${y + h - radius}`,
    `Q ${x + w} ${y + h} ${x + w - radius} ${y + h}`,
    `L ${x + radius} ${y + h}`,
    `Q ${x} ${y + h} ${x} ${y + h - radius}`,
    `L ${x} ${y + radius}`,
    `Q ${x} ${y} ${x + radius} ${y}`,
    "Z",
  ].join(" ");
}

function pointsOf(el) {
  const x = num(el.x, 0);
  const y = num(el.y, 0);
  const raw = Array.isArray(el.points) ? el.points : [[0, 0]];
  return raw.map((point) => [x + num(point[0], 0), y + num(point[1], 0)]);
}

function wrapElementGroup(document, svg, el, cx, cy) {
  const angle = num(el.angle, 0);
  const opacity = el.opacity !== undefined && el.opacity !== null ? num(el.opacity, 100) : 100;
  if (angle === 0 && opacity >= 100) {
    return svg;
  }
  const g = document.createElementNS(NS, "g");
  if (angle !== 0) {
    const deg = (angle * 180) / Math.PI;
    g.setAttribute("transform", `rotate(${deg} ${cx} ${cy})`);
  }
  if (opacity < 100) {
    g.setAttribute("opacity", String(Math.max(0, Math.min(1, opacity / 100))));
  }
  svg.appendChild(g);
  return g;
}

function drawElement(rc, document, svg, el, byId) {
  if (el.isDeleted) return;
  const type = String(el.type || "rectangle");
  const x = num(el.x, 0);
  const y = num(el.y, 0);
  const w = num(el.width, 120);
  const h = num(el.height, 60);
  const style = optionsOf(el);

  if (type === "ellipse") {
    const target = wrapElementGroup(document, svg, el, x + w / 2, y + h / 2);
    target.appendChild(rc.ellipse(x + w / 2, y + h / 2, w, h, style));
    addText(document, target, x + w / 2, y + h / 2, textOf(el), el.fontSize, el.strokeColor);
    return;
  }
  if (type === "diamond") {
    const target = wrapElementGroup(document, svg, el, x + w / 2, y + h / 2);
    const pts = [
      [x + w / 2, y],
      [x + w, y + h / 2],
      [x + w / 2, y + h],
      [x, y + h / 2],
    ];
    target.appendChild(rc.polygon(pts, style));
    addText(document, target, x + w / 2, y + h / 2, textOf(el), el.fontSize, el.strokeColor);
    return;
  }
  if (type === "line" || type === "arrow" || type === "freedraw") {
    const pts = pointsOf(el);
    if (pts.length >= 2) {
      const target = wrapElementGroup(document, svg, el, pts[0][0], pts[0][1]);
      target.appendChild(type === "freedraw" ? rc.curve(pts, style) : rc.linearPath(pts, style));
      if (type === "arrow") {
        const end = pts[pts.length - 1];
        const prev = pts[pts.length - 2];
        arrowHead(document, target, prev[0], prev[1], end[0], end[1], style.stroke);
      }
      const mid = pts[Math.floor(pts.length / 2)];
      addText(document, target, mid[0], mid[1] - 10, textOf(el), el.fontSize, el.strokeColor);
    }
    return;
  }
  if (type === "text") {
    let tx = x;
    let ty = y;
    let align = el.textAlign || "center";
    if (el.containerId && byId.has(String(el.containerId))) {
      const host = byId.get(String(el.containerId));
      tx = num(host.x, 0) + num(host.width, 120) / 2;
      ty = num(host.y, 0) + num(host.height, 60) / 2;
      align = "center";
    } else if (el.width !== undefined && el.height !== undefined) {
      tx = align === "left" ? x : align === "right" ? x + num(el.width, 0) : x + num(el.width, 0) / 2;
      ty = y + num(el.height, 0) / 2;
    }
    const target = wrapElementGroup(document, svg, el, tx, ty);
    addText(document, target, tx, ty, textOf(el), el.fontSize || 20, el.strokeColor, align);
    return;
  }
  if (type === "image") {
    const target = wrapElementGroup(document, svg, el, x + w / 2, y + h / 2);
    target.appendChild(rc.rectangle(x, y, w, h, style));
    addText(document, target, x + w / 2, y + h / 2, textOf(el) || "image", el.fontSize, el.strokeColor);
    return;
  }
  const target = wrapElementGroup(document, svg, el, x + w / 2, y + h / 2);
  const safeW = Math.max(w, 1);
  const safeH = Math.max(h, 1);
  if (el.roundness) {
    const radius = Math.min(safeW, safeH) * 0.15;
    target.appendChild(rc.path(roundedRectPath(x, y, safeW, safeH, radius), style));
  } else {
    target.appendChild(rc.rectangle(x, y, safeW, safeH, style));
  }
  addText(document, target, x + safeW / 2, y + safeH / 2, textOf(el), el.fontSize, el.strokeColor);
}

function estimateTextSize(value, fontSize) {
  const text = String(value || "");
  if (!text) return { w: 0, h: 0 };
  const size = num(fontSize, 16);
  const lines = text.split(/\r?\n/);
  let maxUnits = 0;
  for (const line of lines) {
    let units = 0;
    for (const ch of line) {
      units += ch.charCodeAt(0) > 0x2e80 ? 1.05 : 0.65;
    }
    if (units > maxUnits) maxUnits = units;
  }
  return {
    w: maxUnits * size,
    h: lines.length * size * 1.3,
  };
}

function bounds(elements, byId) {
  let minX = Infinity;
  let minY = Infinity;
  let maxX = -Infinity;
  let maxY = -Infinity;
  const include = (x1, y1, x2, y2) => {
    minX = Math.min(minX, x1, x2);
    minY = Math.min(minY, y1, y2);
    maxX = Math.max(maxX, x1, x2);
    maxY = Math.max(maxY, y1, y2);
  };
  for (const el of elements) {
    if (el.isDeleted) continue;
    const type = String(el.type || "rectangle");
    const x = num(el.x, 0);
    const y = num(el.y, 0);
    if (type === "line" || type === "arrow" || type === "freedraw") {
      const pts = pointsOf(el);
      for (const point of pts) {
        include(point[0], point[1], point[0], point[1]);
      }
      const label = textOf(el);
      if (label && pts.length >= 2) {
        const mid = pts[Math.floor(pts.length / 2)];
        const t = estimateTextSize(label, el.fontSize || 16);
        include(mid[0] - t.w / 2, mid[1] - 10 - t.h / 2, mid[0] + t.w / 2, mid[1] - 10 + t.h / 2);
      }
      continue;
    }
    if (type === "text") {
      if (el.containerId && byId.has(String(el.containerId))) {
        continue;
      }
      const t = estimateTextSize(textOf(el), el.fontSize || 20);
      const w = Math.max(num(el.width, 0), t.w);
      const h = Math.max(num(el.height, 0), t.h);
      if (el.width !== undefined && el.height !== undefined) {
        include(x, y, x + w, y + h);
      } else {
        include(x - w / 2, y - h / 2, x + w / 2, y + h / 2);
      }
      continue;
    }
    const w = Math.max(num(el.width, 120), 1);
    const h = Math.max(num(el.height, 60), 1);
    include(x, y, x + w, y + h);
    const label = textOf(el);
    if (label) {
      const t = estimateTextSize(label, el.fontSize || 16);
      const cx = x + w / 2;
      const cy = y + h / 2;
      include(cx - t.w / 2, cy - t.h / 2, cx + t.w / 2, cy + t.h / 2);
    }
  }
  if (!Number.isFinite(minX)) return { x: 0, y: 0, w: 400, h: 240 };
  const pad = 28;
  return {
    x: minX - pad,
    y: minY - pad,
    w: Math.max(32, maxX - minX + pad * 2),
    h: Math.max(32, maxY - minY + pad * 2),
  };
}

export function drawScene(scene, backgroundOverride) {
  const { elements, warnings, appState } = elementsOf(scene);
  const active = elements.filter((el) => el && !el.isDeleted);
  if (!active.length) throw new Error("scene has no elements to draw");
  if (active.length > 5000) throw new Error("scene exceeds 5000 elements");

  const byId = new Map();
  for (const el of active) {
    if (el.id != null) byId.set(String(el.id), el);
  }

  const dom = new JSDOM("<!doctype html><body></body>");
  const document = dom.window.document;
  const svg = document.createElementNS(NS, "svg");
  document.body.appendChild(svg);
  const box = bounds(active, byId);
  svg.setAttribute("xmlns", NS);
  svg.setAttribute("width", String(Math.ceil(box.w)));
  svg.setAttribute("height", String(Math.ceil(box.h)));
  svg.setAttribute("viewBox", `${box.x} ${box.y} ${box.w} ${box.h}`);

  const bg = backgroundOverride || appState.viewBackgroundColor || "";
  if (bg && String(bg).trim().toLowerCase() !== "transparent") {
    const rect = document.createElementNS(NS, "rect");
    rect.setAttribute("x", String(box.x));
    rect.setAttribute("y", String(box.y));
    rect.setAttribute("width", String(box.w));
    rect.setAttribute("height", String(box.h));
    rect.setAttribute("fill", String(bg));
    svg.appendChild(rect);
  }

  const rc = rough.svg(svg);
  for (const el of active) drawElement(rc, document, svg, el, byId);
  return {
    svg: svg.outerHTML,
    warnings,
    count: active.length,
    width: box.w,
    height: box.h,
    background: bg || "#ffffff",
  };
}

export async function renderExcalidraw(pool, payload) {
  let drawn;
  try {
    drawn = drawScene(payload.scene, payload.background);
  } catch (error) {
    return { ok: false, repairable: true, message: error.message || String(error) };
  }
  if (!payload.output) {
    return { ok: true, elements: drawn.count, warnings: drawn.warnings };
  }
  const out = path.resolve(String(payload.output));
  fs.mkdirSync(path.dirname(out), { recursive: true });
  if (payload.format === "png") {
    await renderSvgToPng(pool, drawn.svg, out, drawn.width, drawn.height, {
      scale: payload.scale || 1,
      background: payload.background || drawn.background || "#ffffff",
    });
  } else {
    fs.writeFileSync(out, drawn.svg, "utf8");
  }
  return {
    ok: true,
    output: out,
    bytes: fs.statSync(out).size,
    elements: drawn.count,
    warnings: drawn.warnings,
  };
}
