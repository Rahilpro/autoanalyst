"use client";

import { useEffect, useMemo, useRef } from "react";
import { animate, useReducedMotion } from "motion/react";
import type { DatasetAnalysis } from "@/lib/datasets/types";

const completedValues = new WeakMap<DatasetAnalysis, Set<string>>();

export default function AnimatedValue({ analysis, id, value, suffix = "", decimals = 0 }: { analysis: DatasetAnalysis; id: string; value: number; suffix?: string; decimals?: number }) {
  const ref = useRef<HTMLSpanElement>(null);
  const reduceMotion = useReducedMotion();
  const formatter = useMemo(() => new Intl.NumberFormat("en-US", { minimumFractionDigits: decimals, maximumFractionDigits: decimals }), [decimals]);
  const finalText = `${formatter.format(value)}${suffix}`;
  const canAnimate = !reduceMotion && value !== 0;

  useEffect(() => {
    if (!ref.current) return;
    if (!canAnimate) {
      ref.current.textContent = finalText;
      return;
    }
    let controls: ReturnType<typeof animate> | undefined;
    const frame = requestAnimationFrame(() => {
      if (!ref.current) return;
      let ids = completedValues.get(analysis);
      if (ids?.has(id)) {
        ref.current.textContent = finalText;
        return;
      }
      if (!ids) {
        ids = new Set<string>();
        completedValues.set(analysis, ids);
      }
      ids.add(id);
      ref.current.textContent = `${formatter.format(0)}${suffix}`;
      controls = animate(0, value, {
        duration: 0.76,
        ease: "easeOut",
        onUpdate: (current) => {
          if (ref.current) ref.current.textContent = `${formatter.format(current)}${suffix}`;
        },
      });
    });
    return () => {
      cancelAnimationFrame(frame);
      controls?.stop();
    };
  }, [analysis, canAnimate, finalText, formatter, id, suffix, value]);

  return <strong><span ref={ref} aria-hidden="true">{canAnimate ? `${formatter.format(0)}${suffix}` : finalText}</span><span className="sr-only">{finalText}</span></strong>;
}
