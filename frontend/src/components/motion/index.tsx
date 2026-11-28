import {
  motion,
  useReducedMotion,
  useMotionValue,
  useSpring,
  useScroll,
} from "motion/react";
import type { ReactNode } from "react";
import { useUI } from "../../lib/store";
export const motionTokens = {
  duration: { fast: 0.16, normal: 0.25, slow: 0.55 },
  ease: [0.22, 1, 0.36, 1] as const,
  spring: { type: "spring" as const, stiffness: 330, damping: 30 },
};
export function Reveal({
  children,
  delay = 0,
  className = "",
}: {
  children: ReactNode;
  delay?: number;
  className?: string;
}) {
  const preferred = useReducedMotion();
  const low = useUI((s) => s.motion) === "low";
  const reduced = preferred || low;
  return (
    <motion.div
      className={className}
      initial={reduced ? false : { opacity: 0, y: 16 }}
      whileInView={{ opacity: 1, y: 0 }}
      viewport={{ once: true, margin: "-20px" }}
      transition={{ duration: 0.5, delay, ease: motionTokens.ease }}
    >
      {children}
    </motion.div>
  );
}
export function TextReveal({
  text,
  className = "",
}: {
  text: string;
  className?: string;
}) {
  const preferred = useReducedMotion();
  const low = useUI((s) => s.motion) === "low";
  const reduce = preferred || low;
  return (
    <span className={className}>
      <span className="sr-only">{text}</span>
      {[...text].map((char, i) => (
        <span className="char-mask" aria-hidden="true" key={i}>
          <motion.span
            initial={reduce ? false : { y: "110%", opacity: 0 }}
            animate={{ y: 0, opacity: 1 }}
            transition={{
              duration: 0.6,
              delay: 0.12 + i * 0.035,
              ease: motionTokens.ease,
            }}
          >
            {char === " " ? "\u00a0" : char}
          </motion.span>
        </span>
      ))}
    </span>
  );
}
export function Magnetic({ children }: { children: ReactNode }) {
  const x = useMotionValue(0),
    y = useMotionValue(0),
    sx = useSpring(x, { stiffness: 220, damping: 20 }),
    sy = useSpring(y, { stiffness: 220, damping: 20 });
  const preferred = useReducedMotion();
  const low = useUI((s) => s.motion) === "low";
  const reduced = preferred || low;
  return (
    <motion.div
      style={{ x: sx, y: sy, display: "inline-flex" }}
      onPointerMove={(e) => {
        if (reduced || e.pointerType !== "mouse") return;
        const b = e.currentTarget.getBoundingClientRect();
        x.set((e.clientX - b.x - b.width / 2) * 0.15);
        y.set((e.clientY - b.y - b.height / 2) * 0.15);
      }}
      onPointerLeave={() => {
        x.set(0);
        y.set(0);
      }}
    >
      {children}
    </motion.div>
  );
}
export function ScrollProgress() {
  const { scrollYProgress } = useScroll();
  return (
    <motion.div
      className="scroll-progress"
      style={{ scaleX: scrollYProgress }}
    />
  );
}
export function AnimatedNumber({ value }: { value: number }) {
  const preferred = useReducedMotion();
  const low = useUI((s) => s.motion) === "low";
  if (preferred || low) return <span>{value.toLocaleString()}</span>;
  return (
    <motion.span
      key={value}
      initial={{ opacity: 0.3, y: 6 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.25 }}
    >
      {value.toLocaleString()}
    </motion.span>
  );
}
