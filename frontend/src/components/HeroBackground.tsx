"use client";

import { useEffect, useRef } from "react";

type Point = { x: number; y: number; vx: number; vy: number; radius: number };
export default function HeroBackground() {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const canvas = canvasRef.current;
    const context = canvas?.getContext("2d", { alpha: true });
    if (!canvas || !context) return;
    const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const mobile = window.matchMedia("(max-width: 700px)");
    const pointer = { x: 0, y: 0, targetX: 0, targetY: 0 };
    let width = 0, height = 0, frame = 0, visible = !document.hidden;
    let points: Point[] = [];
    const resize = () => {
      const rect = canvas.getBoundingClientRect();
      const ratio = Math.min(window.devicePixelRatio || 1, 1.5);
      width = rect.width; height = rect.height;
      canvas.width = Math.floor(width * ratio); canvas.height = Math.floor(height * ratio);
      context.setTransform(ratio, 0, 0, ratio, 0, 0);
      const count = mobile.matches ? 13 : 27;
      points = Array.from({ length: count }, (_, i) => ({ x: ((i * 83 + 41) % 997) / 997 * width, y: ((i * 137 + 19) % 991) / 991 * height, vx: reduceMotion ? 0 : ((i % 3) - 1) * 0.075, vy: reduceMotion ? 0 : ((i % 4) - 1.5) * 0.045, radius: i % 5 === 0 ? 2.2 : 1.35 }));
    };
    const onPointer = (event: PointerEvent) => { pointer.targetX = (event.clientX / window.innerWidth - 0.5) * 11; pointer.targetY = (event.clientY / window.innerHeight - 0.5) * 8; };
    const draw = () => {
      if (!visible) { frame = 0; return; }
      context.clearRect(0, 0, width, height);
      if (!reduceMotion) { pointer.x += (pointer.targetX - pointer.x) * 0.025; pointer.y += (pointer.targetY - pointer.y) * 0.025; }
      points.forEach((point, index) => {
        point.x += point.vx; point.y += point.vy;
        if (point.x < 0 || point.x > width) point.vx *= -1;
        if (point.y < 0 || point.y > height) point.vy *= -1;
        const x = point.x + pointer.x, y = point.y + pointer.y;
        context.beginPath(); context.arc(x, y, point.radius, 0, Math.PI * 2);
        context.fillStyle = index % 4 === 0 ? "rgba(43, 133, 255, .45)" : "rgba(90, 190, 220, .3)"; context.fill();
        for (let next = index + 1; next < Math.min(index + 4, points.length); next++) {
          const other = points[next]; const ox = other.x + pointer.x, oy = other.y + pointer.y;
          const distance = Math.hypot(x - ox, y - oy);
          if (distance < (mobile.matches ? 112 : 148)) {
            context.beginPath(); context.moveTo(x, y); context.lineTo(ox, oy);
            context.strokeStyle = `rgba(73, 148, 225, ${(1 - distance / 148) * 0.13})`; context.lineWidth = 0.7; context.stroke();
          }
        }
      });
      if (!reduceMotion) frame = requestAnimationFrame(draw);
    };
    const start = () => { if (visible && !frame && !reduceMotion) frame = requestAnimationFrame(draw); };
    const onVisibility = () => { visible = !document.hidden; if (!visible && frame) cancelAnimationFrame(frame); else { frame = 0; if (reduceMotion) draw(); else start(); } };
    resize();
    if (reduceMotion) draw(); else start();
    window.addEventListener("resize", resize); window.addEventListener("pointermove", onPointer, { passive: true }); document.addEventListener("visibilitychange", onVisibility);
    return () => { cancelAnimationFrame(frame); window.removeEventListener("resize", resize); window.removeEventListener("pointermove", onPointer); document.removeEventListener("visibilitychange", onVisibility); };
  }, []);
  return <div className="hero-mesh" aria-hidden="true"><canvas ref={canvasRef} className="hero-canvas" /></div>;
}
