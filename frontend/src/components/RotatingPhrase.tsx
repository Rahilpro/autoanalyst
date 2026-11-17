"use client";

import { AnimatePresence, motion, useReducedMotion } from "motion/react";
import { useEffect, useState } from "react";

const phrases = ["Clean your data", "Discover patterns", "Build dashboards", "Run A/B tests"];
export default function RotatingPhrase() {
  const [index, setIndex] = useState(0);
  const reduceMotion = useReducedMotion();
  useEffect(() => {
    if (reduceMotion) return;
    const timer = window.setInterval(() => setIndex((value) => (value + 1) % phrases.length), 2600);
    return () => window.clearInterval(timer);
  }, [reduceMotion]);
  return (
    <div className="rotating-line" aria-live="polite" aria-atomic="true">
      <span className="rotating-prefix">Make room to</span>
      <AnimatePresence mode="wait" initial={false}>
        <motion.span key={phrases[index]} className="rotating-phrase" initial={reduceMotion ? false : { opacity: 0, y: 9 }} animate={{ opacity: 1, y: 0 }} exit={reduceMotion ? undefined : { opacity: 0, y: -8 }} transition={{ duration: 0.32 }}>{phrases[index]}</motion.span>
      </AnimatePresence>
    </div>
  );
}
