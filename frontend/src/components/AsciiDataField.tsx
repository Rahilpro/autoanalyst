"use client";

import Link from "next/link";
import { ArrowRight, ChartNoAxesCombined, Download, FlaskConical, ScanSearch, Upload } from "lucide-react";
import { motion, useReducedMotion } from "motion/react";
import { useEffect, useRef } from "react";

const glyphs = "0123456789.,%#+";
const lensRadius = 200;
const backgroundFrameMs = 1000 / 30;
const sweepDurationMs = 7000;
const chartStops: ReadonlyArray<readonly [number, number]> = [
  [0.12, 0.68],
  [0.31, 0.56],
  [0.49, 0.6],
  [0.68, 0.39],
  [0.86, 0.29],
];
const palette = [
  { color: "rgba(116, 139, 172, .14)", weight: 400 },
  { color: "rgba(129, 153, 187, .22)", weight: 400 },
  { color: "rgba(146, 170, 202, .31)", weight: 400 },
  { color: "rgba(37, 99, 235, .56)", weight: 400 },
  { color: "rgba(37, 99, 235, .72)", weight: 600 },
  { color: "rgba(6, 182, 212, .78)", weight: 500 },
  { color: "rgba(6, 182, 212, .94)", weight: 700 },
  { color: "rgba(201, 241, 255, .98)", weight: 700 },
  { color: "rgba(255, 255, 255, 1)", weight: 700 },
];

const steps = [
  { title: "Upload", status: "Available", icon: Upload },
  { title: "Analyze", status: "Available", icon: ScanSearch },
  { title: "Visualize", status: "Available", icon: ChartNoAxesCombined },
  { title: "Experiment", status: "Available", icon: FlaskConical },
  { title: "Export", status: "Available", icon: Download },
];

function clamp(value: number, min: number, max: number) {
  return Math.min(max, Math.max(min, value));
}

function distanceToSegment(x: number, y: number, x1: number, y1: number, x2: number, y2: number) {
  const dx = x2 - x1;
  const dy = y2 - y1;
  const lengthSquared = dx * dx + dy * dy;
  const progress = lengthSquared === 0 ? 0 : clamp(((x - x1) * dx + (y - y1) * dy) / lengthSquared, 0, 1);
  return Math.hypot(x - (x1 + progress * dx), y - (y1 + progress * dy));
}

function chartY(progress: number, height: number) {
  for (let index = 0; index < chartStops.length - 1; index += 1) {
    const [startX, startY] = chartStops[index];
    const [endX, endY] = chartStops[index + 1];
    if (progress <= endX) {
      const localProgress = clamp((progress - startX) / (endX - startX), 0, 1);
      return (startY + (endY - startY) * localProgress) * height;
    }
  }
  return chartStops[chartStops.length - 1][1] * height;
}

function CanvasField({ reducedMotion }: { reducedMotion: boolean }) {
  const hostRef = useRef<HTMLDivElement>(null);
  const fieldCanvasRef = useRef<HTMLCanvasElement>(null);
  const lensCanvasRef = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    const host = hostRef.current;
    const interactionTarget = host?.parentElement;
    const fieldCanvas = fieldCanvasRef.current;
    const lensCanvas = lensCanvasRef.current;
    const fieldContext = fieldCanvas?.getContext("2d", { alpha: true });
    const lensContext = lensCanvas?.getContext("2d", { alpha: true });
    if (!host || !interactionTarget || !fieldCanvas || !lensCanvas || !fieldContext || !lensContext) return;

    const mediaQuery = window.matchMedia("(prefers-reduced-motion: reduce)");
    const glyphAtlas = document.createElement("canvas");
    const atlasContext = glyphAtlas.getContext("2d");
    if (!atlasContext) return;

    let width = 1;
    let height = 1;
    let pixelRatio = 1;
    let columns = 1;
    let rows = 1;
    let cell = 14;
    let lastBackgroundFrame = -Infinity;
    let lastStatsUpdate = 0;
    let renderTotal = 0;
    let renderFrames = 0;
    let animationFrame = 0;
    let isVisible = false;
    let isReduced = reducedMotion || mediaQuery.matches;
    let hasPointer = false;
    let pointerInside = false;
    let lastPointerTime = 0;
    let pointerLeaveTime = 0;
    let pointerX = 0;
    let pointerY = 0;
    let lensX = 0;
    let lensY = 0;
    let lensInitialized = false;
    let startedAt = performance.now();
    let characterIndexes = new Uint8Array(0);
    let phases = new Float32Array(0);
    let lineStrength = new Uint8Array(0);
    let barStrength = new Uint8Array(0);

    const configureAtlas = () => {
      glyphAtlas.width = Math.ceil(cell * glyphs.length * palette.length);
      glyphAtlas.height = Math.ceil(cell);
      atlasContext.clearRect(0, 0, glyphAtlas.width, glyphAtlas.height);
      atlasContext.textAlign = "center";
      atlasContext.textBaseline = "middle";
      palette.forEach((style, styleIndex) => {
        atlasContext.fillStyle = style.color;
        atlasContext.font = `${style.weight} ${Math.max(9, Math.floor(cell * 0.78))}px ui-monospace, SFMono-Regular, Menlo, Consolas, monospace`;
        for (let characterIndex = 0; characterIndex < glyphs.length; characterIndex += 1) {
          const x = (styleIndex * glyphs.length + characterIndex) * cell + cell / 2;
          atlasContext.fillText(glyphs[characterIndex], x, cell / 2);
        }
      });
    };

    const drawGlyph = (context: CanvasRenderingContext2D, index: number, style: number, x: number, y: number) => {
      const sourceX = (style * glyphs.length + characterIndexes[index]) * cell;
      context.drawImage(glyphAtlas, sourceX, 0, cell, cell, x, y, cell, cell);
    };

    const drawField = (time: number) => {
      fieldContext.clearRect(0, 0, width, height);
      for (let row = 0; row < rows; row += 1) {
        const y = row * cell;
        for (let column = 0; column < columns; column += 1) {
          const index = row * columns + column;
          const x = column * cell;
          const wave = 0.5 + 0.5 * Math.sin(phases[index] + column * 0.075 + row * 0.024 + time * 0.00038);
          const style = wave > 0.82 ? 2 : wave > 0.5 ? 1 : 0;
          const drift = Math.sin(phases[index] + time * 0.00024) * 1.4;
          fieldContext.globalAlpha = 0.76 + wave * 0.24;
          drawGlyph(fieldContext, index, style, x, y + drift);
        }
      }
      fieldContext.globalAlpha = 1;
    };

    const drawLens = (time: number, resolved = false) => {
      lensContext.clearRect(0, 0, width, height);
      if (resolved) {
        for (let index = 0; index < characterIndexes.length; index += 1) {
          const line = lineStrength[index];
          const bar = barStrength[index];
          if (line === 0 && bar === 0) continue;
          const style = line > 0 ? Math.min(8, 5 + line) : Math.min(7, 4 + bar);
          const x = (index % columns) * cell;
          const y = Math.floor(index / columns) * cell;
          lensContext.globalAlpha = line > 0 ? 0.9 : 0.62;
          drawGlyph(lensContext, index, style, x, y);
        }
        lensContext.globalAlpha = 1;
        return;
      }

      const progress = ((time - startedAt) % sweepDurationMs) / sweepDurationMs;
      const autoX = progress * width;
      const autoY = chartY(progress, height) + Math.sin(progress * Math.PI * 2) * height * 0.018;
      const autoOpacity = Math.sin(progress * Math.PI);
      let pointerWeight = 0;
      if (hasPointer) {
        if (pointerInside) pointerWeight = clamp(1 - Math.max(0, time - lastPointerTime - 1900) / 1000, 0, 1);
        else pointerWeight = clamp(1 - (time - pointerLeaveTime) / 700, 0, 1);
      }
      const targetX = autoX + (pointerX - autoX) * pointerWeight;
      const targetY = autoY + (pointerY - autoY) * pointerWeight;
      const lensOpacity = autoOpacity + (1 - autoOpacity) * pointerWeight;
      if (!lensInitialized) {
        lensX = targetX;
        lensY = targetY;
        lensInitialized = true;
      } else {
        lensX += (targetX - lensX) * 0.13;
        lensY += (targetY - lensY) * 0.13;
      }

      const firstColumn = clamp(Math.floor((lensX - lensRadius) / cell), 0, columns - 1);
      const lastColumn = clamp(Math.ceil((lensX + lensRadius) / cell), 0, columns - 1);
      const firstRow = clamp(Math.floor((lensY - lensRadius) / cell), 0, rows - 1);
      const lastRow = clamp(Math.ceil((lensY + lensRadius) / cell), 0, rows - 1);
      const radiusSquared = lensRadius * lensRadius;
      for (let row = firstRow; row <= lastRow; row += 1) {
        for (let column = firstColumn; column <= lastColumn; column += 1) {
          const index = row * columns + column;
          const centerX = column * cell + cell / 2;
          const centerY = row * cell + cell / 2;
          const dx = centerX - lensX;
          const dy = centerY - lensY;
          const distanceSquared = dx * dx + dy * dy;
          if (distanceSquared > radiusSquared) continue;
          const distance = Math.sqrt(distanceSquared);
          const falloff = Math.pow(1 - distance / lensRadius, 1.7) * lensOpacity;
          const ripple = Math.sin(distance * 0.038 - time * 0.003) * 3.2 * falloff;
          const displacement = distance > 0 ? ripple / distance : 0;
          const line = lineStrength[index];
          const bar = barStrength[index];
          let style = 3 + Math.min(2, Math.floor(falloff * 3));
          if (line > 0) style = Math.min(8, 5 + Math.floor(line * falloff));
          else if (bar > 0) style = Math.min(7, 4 + Math.floor(bar * falloff));
          lensContext.globalAlpha = line > 0
            ? 0.2 + falloff * 0.8
            : bar > 0
              ? 0.2 + falloff * 0.58
              : Math.max(0.08, falloff);
          drawGlyph(
            lensContext,
            index,
            style,
            column * cell + dx * displacement,
            row * cell + dy * displacement,
          );
        }
      }
      lensContext.globalAlpha = 1;
    };

    const renderStatic = () => {
      drawField(performance.now());
      drawLens(performance.now(), true);
      host.dataset.rendering = "static";
    };

    const resize = () => {
      const bounds = host.getBoundingClientRect();
      width = Math.max(1, bounds.width);
      height = Math.max(1, bounds.height);
      cell = width <= 760 ? 12 : 14;
      const maxRatio = width <= 760 ? 1.5 : 2;
      pixelRatio = Math.min(window.devicePixelRatio || 1, maxRatio);
      columns = Math.ceil(width / cell);
      rows = Math.ceil(height / cell);
      fieldCanvas.width = Math.ceil(width * pixelRatio);
      fieldCanvas.height = Math.ceil(height * pixelRatio);
      lensCanvas.width = Math.ceil(width * pixelRatio);
      lensCanvas.height = Math.ceil(height * pixelRatio);
      fieldContext.setTransform(pixelRatio, 0, 0, pixelRatio, 0, 0);
      lensContext.setTransform(pixelRatio, 0, 0, pixelRatio, 0, 0);
      characterIndexes = new Uint8Array(columns * rows);
      phases = new Float32Array(columns * rows);
      lineStrength = new Uint8Array(columns * rows);
      barStrength = new Uint8Array(columns * rows);
      configureAtlas();

      const chartPoints = [
        [width * 0.12, height * 0.68],
        [width * 0.31, height * 0.56],
        [width * 0.49, height * 0.6],
        [width * 0.68, height * 0.39],
        [width * 0.86, height * 0.29],
      ];
      const barCenters = [0.54, 0.63, 0.72, 0.81, 0.9];
      const barHeights = [0.17, 0.26, 0.34, 0.43, 0.52];
      const baseline = height * 0.78;
      for (let row = 0; row < rows; row += 1) {
        for (let column = 0; column < columns; column += 1) {
          const index = row * columns + column;
          const hash = Math.imul(index + 19, 0x45d9f3b) >>> 0;
          characterIndexes[index] = hash % glyphs.length;
          phases[index] = ((Math.imul(hash ^ (hash >>> 16), 0x45d9f3b) >>> 0) % 10000) / 1000;
          const x = column * cell + cell / 2;
          const y = row * cell + cell / 2;
          let nearestLine = Infinity;
          for (let point = 0; point < chartPoints.length - 1; point += 1) {
            const a = chartPoints[point];
            const b = chartPoints[point + 1];
            nearestLine = Math.min(nearestLine, distanceToSegment(x, y, a[0], a[1], b[0], b[1]));
          }
          if (nearestLine < cell * 0.75) lineStrength[index] = 3;
          else if (nearestLine < cell * 1.6) lineStrength[index] = 2;
          else if (nearestLine < cell * 2.4) lineStrength[index] = 1;
          for (let point = 0; point < chartPoints.length; point += 1) {
            if (Math.hypot(x - chartPoints[point][0], y - chartPoints[point][1]) <= cell * 1.2) {
              lineStrength[index] = 4;
              break;
            }
          }

          for (let bar = 0; bar < barCenters.length; bar += 1) {
            const barX = width * barCenters[bar];
            const barTop = baseline - height * barHeights[bar];
            if (Math.abs(x - barX) <= Math.max(cell * 0.72, width * 0.009) && y >= barTop && y <= baseline) {
              barStrength[index] = y < barTop + cell * 1.5 ? 2 : 1;
              break;
            }
          }
        }
      }
      lensInitialized = false;
      lastBackgroundFrame = -Infinity;
      if (isReduced) renderStatic();
      else drawField(performance.now());
    };

    const pause = () => {
      if (animationFrame !== 0) window.cancelAnimationFrame(animationFrame);
      animationFrame = 0;
      if (!isReduced) host.dataset.rendering = "paused";
    };

    const frame = (time: number) => {
      animationFrame = 0;
      if (!isVisible || document.visibilityState === "hidden" || isReduced) return;
      const renderStart = performance.now();
      if (time - lastBackgroundFrame >= backgroundFrameMs) {
        drawField(time);
        lastBackgroundFrame = time;
      }
      drawLens(time);
      const renderEnd = performance.now();
      renderTotal += renderEnd - renderStart;
      renderFrames += 1;
      if (time - lastStatsUpdate >= 1000 && renderFrames > 0) {
        host.dataset.averageRenderMs = (renderTotal / renderFrames).toFixed(3);
        renderTotal = 0;
        renderFrames = 0;
        lastStatsUpdate = time;
      }
      animationFrame = window.requestAnimationFrame(frame);
    };

    const start = () => {
      if (!isVisible || document.visibilityState === "hidden") return;
      if (isReduced) {
        pause();
        renderStatic();
        return;
      }
      if (animationFrame === 0) {
        host.dataset.rendering = "active";
        animationFrame = window.requestAnimationFrame(frame);
      }
    };

    const onPointerMove = (event: PointerEvent) => {
      if (event.pointerType !== "mouse" && event.pointerType !== "pen") return;
      const bounds = host.getBoundingClientRect();
      pointerX = event.clientX - bounds.left;
      pointerY = event.clientY - bounds.top;
      pointerInside = true;
      hasPointer = true;
      lastPointerTime = performance.now();
    };
    const onPointerDown = (event: PointerEvent) => {
      if (event.pointerType !== "touch") return;
      const bounds = host.getBoundingClientRect();
      pointerX = event.clientX - bounds.left;
      pointerY = event.clientY - bounds.top;
      pointerInside = false;
      hasPointer = true;
      lastPointerTime = performance.now();
      pointerLeaveTime = lastPointerTime + 1400;
    };
    const onPointerLeave = () => {
      if (!pointerInside) return;
      pointerInside = false;
      pointerLeaveTime = performance.now();
    };
    const onVisibilityChange = () => {
      if (document.visibilityState === "hidden") pause();
      else start();
    };
    const onMotionPreferenceChange = (event: MediaQueryListEvent) => {
      isReduced = event.matches;
      if (isReduced) {
        pause();
        renderStatic();
      } else {
        startedAt = performance.now();
        start();
      }
    };

    const intersectionObserver = new IntersectionObserver(([entry]) => {
      isVisible = entry.isIntersecting;
      if (isVisible) start();
      else pause();
    }, { threshold: 0.01 });
    const resizeObserver = new ResizeObserver(resize);
    intersectionObserver.observe(host);
    resizeObserver.observe(host);
    interactionTarget.addEventListener("pointermove", onPointerMove, { passive: true });
    interactionTarget.addEventListener("pointerdown", onPointerDown, { passive: true });
    interactionTarget.addEventListener("pointerleave", onPointerLeave, { passive: true });
    document.addEventListener("visibilitychange", onVisibilityChange);
    mediaQuery.addEventListener("change", onMotionPreferenceChange);
    resize();

    return () => {
      pause();
      intersectionObserver.disconnect();
      resizeObserver.disconnect();
      interactionTarget.removeEventListener("pointermove", onPointerMove);
      interactionTarget.removeEventListener("pointerdown", onPointerDown);
      interactionTarget.removeEventListener("pointerleave", onPointerLeave);
      document.removeEventListener("visibilitychange", onVisibilityChange);
      mediaQuery.removeEventListener("change", onMotionPreferenceChange);
    };
  }, [reducedMotion]);

  return (
    <div ref={hostRef} className="ascii-canvas-stack" aria-hidden="true" data-rendering="paused">
      <canvas ref={fieldCanvasRef} className="ascii-field-canvas" />
      <canvas ref={lensCanvasRef} className="ascii-lens-canvas" />
    </div>
  );
}

export default function AsciiDataField() {
  const reducedMotion = useReducedMotion();
  return (
    <section className="ascii-data-section" data-scrollspy-section="ascii-field" aria-labelledby="ascii-data-title">
      <CanvasField reducedMotion={Boolean(reducedMotion)} />
      <div className="ascii-data-vignette" aria-hidden="true" />
      <motion.div
        className="ascii-data-content"
        initial={reducedMotion ? false : { opacity: 0, y: 16 }}
        whileInView={{ opacity: 1, y: 0 }}
        viewport={{ once: true, amount: 0.18 }}
        transition={{ duration: reducedMotion ? 0 : 0.55, ease: [0.22, 1, 0.36, 1] }}
      >
        <div className="ascii-data-heading">
          <h2 id="ascii-data-title">Watch data come alive.</h2>
          <p>From scattered information to meaningful insights.</p>
        </div>
        <ul className="ascii-step-list" aria-label="The AutoAnalyst process">
          {steps.map(({ title, status, icon: Icon }) => (
            <li className="ascii-step-chip" key={title}>
              <span className="ascii-step-label"><Icon size={17} strokeWidth={1.8} aria-hidden="true" />{title}</span>
              <span className="ascii-step-status">{status}</span>
            </li>
          ))}
        </ul>
        <Link className="button button-primary button-large ascii-sample-link" href="/workspace">
          Try the sample <ArrowRight size={17} aria-hidden="true" />
        </Link>
      </motion.div>
    </section>
  );
}
