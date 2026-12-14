"use client";
import { useEffect, useRef, useState } from "react";
import type { instrument } from "./scale";

export function Model({ floor, job }: { floor: number; job: number }) {
  const c = useRef<HTMLCanvasElement>(null);
  const host = useRef<HTMLDivElement>(null);
  const control = useRef<ReturnType<typeof instrument>>(undefined);
  const [ready, setReady] = useState(false);
  useEffect(() => {
    const node = c.current!,
      area = host.current!;
    let gone = false;
    const motion = matchMedia("(prefers-reduced-motion: reduce)");
    function remove() {
      control.current?.dispose();
      control.current = undefined;
      setReady(false);
    }
    async function start() {
      if (motion.matches) {
        remove();
        return;
      }
      try {
        const { instrument } = await import("./scale");
        if (gone || motion.matches) return;
        control.current = instrument(node, area);
        if (control.current) setReady(true);
      } catch {
        remove();
      }
    }
    void start();
    motion.addEventListener("change", start);
    node.addEventListener("webglcontextlost", remove);
    return () => {
      gone = true;
      motion.removeEventListener("change", start);
      node.removeEventListener("webglcontextlost", remove);
      control.current?.dispose();
    };
  }, []);
  useEffect(() => {
    if (ready) control.current?.position(floor, job);
  }, [floor, job, ready]);
  const x = 500 - 290 * floor,
    pos = Math.min(86 + job * 320, x - 69);
  return (
    <div className="model" ref={host} aria-hidden="true">
      {!ready && (
        <svg className="fallback" viewBox="0 0 630 420" fill="none">
          <defs>
            <linearGradient id="enamel" x2=".1" y2="1">
              <stop stopColor="#fff" />
              <stop offset="1" stopColor="#d6dfe6" />
            </linearGradient>
            <linearGradient id="rim" x2=".25" y2="1">
              <stop stopColor="#a1aebc" />
              <stop offset=".75" stopColor="#f7faff" />
              <stop offset="1" stopColor="#91a1ad" />
            </linearGradient>
            <linearGradient id="tp" x2=".1" y2="1">
              <stop stopColor="#3e72fc" />
              <stop offset="1" stopColor="#133eae" />
            </linearGradient>
            <filter id="shadow" x="-40%" y="-70%" width="200%" height="260%">
              <feGaussianBlur stdDeviation="14" />
            </filter>
          </defs>
          <g transform="matrix(.86 -.33 .39 .59 7 241)">
            <rect
              x="12"
              y="60"
              width="566"
              height="220"
              rx="25"
              fill="#102C3C"
              opacity=".32"
              filter="url(#shadow)"
            />
            <rect
              x="-5"
              y="43"
              width="580"
              height="216"
              fill="#233649"
              rx="20"
            />
            <rect
              x="-4"
              y="20"
              width="583"
              height="230"
              fill="url(#rim)"
              rx="25"
            />
            <rect width="580" height="216" fill="url(#enamel)" rx="20" />
            <rect
              x="20"
              y="32"
              width="540"
              height="114"
              rx="10"
              fill="#142938"
              stroke="#b0bac3"
              strokeWidth="5"
            />
            {[60, 117].map((z) => (
              <rect
                key={z}
                x="32"
                y={z}
                width="513"
                height="13"
                fill="url(#rim)"
                rx="6"
              />
            ))}
            {Array.from({ length: 51 }, (_, i) => (
              <path
                key={i}
                d={"M" + (40 + i * 10) + " 157v" + (i % 5 === 0 ? 24 : 11)}
                stroke="#2c4353"
                strokeWidth="1.7"
              />
            ))}
            {[0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10].map((i) => (
              <text
                key={i}
                x={40 + i * 50}
                y="202"
                fontFamily="monospace"
                fontSize="14"
                textAnchor="middle"
                fill="#22374c"
              >
                {String(i).padStart(2, "0")}
              </text>
            ))}
            <g transform={"translate(" + pos + " 0)"}>
              <rect
                x="-47"
                y="-17"
                width="99"
                height="162"
                rx="12"
                fill="#103692"
              />
              <rect
                x="-46"
                y="-26"
                width="103"
                height="124"
                rx="12"
                fill="url(#tp)"
              />
              <text
                x="-29"
                y="56"
                fill="white"
                fontSize="52"
                fontWeight="800"
                letterSpacing="-5"
              >
                TP
              </text>
            </g>
            <g transform={"translate(" + x + " 0)"}>
              <rect
                x="-14"
                y="-10"
                width="32"
                height="157"
                rx="5"
                fill="#c8440e"
              />
              <rect
                x="-12"
                y="-18"
                width="34"
                height="125"
                rx="5"
                fill="#ff6928"
              />
            </g>
          </g>
        </svg>
      )}
      <canvas ref={c} className={ready ? "ready" : ""} />
    </div>
  );
}
