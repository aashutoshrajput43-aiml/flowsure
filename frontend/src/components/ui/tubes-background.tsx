"use client";

import React, { useEffect, useRef, useState } from "react";
import { motion } from "framer-motion";
import { cn } from "@/lib/utils";

interface TubesInstance {
  tubes: {
    setColors: (colors: string[]) => void;
    setLightsColors: (colors: string[]) => void;
  };
  dispose?: () => void;
}

const randomColors = (count: number): string[] =>
  new Array(count)
    .fill(0)
    .map(() => "#" + Math.floor(Math.random() * 16777215).toString(16).padStart(6, "0"));

export interface TubesBackgroundProps {
  children?: React.ReactNode;
  className?: string;
  canvasClassName?: string;
  lightsIntensity?: number;
  enableClickInteraction?: boolean;
}

export function TubesBackground({
  children,
  className,
  canvasClassName,
  lightsIntensity = 200,
  enableClickInteraction = true,
}: TubesBackgroundProps) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const [isLoaded, setIsLoaded] = useState(false);
  const tubesRef = useRef<TubesInstance | null>(null);

  useEffect(() => {
    let mounted = true;
    let cleanup: (() => void) | undefined;

    const initTubes = async () => {
      if (!canvasRef.current) return;

      try {
        const moduleUrl =
          "https://cdn.jsdelivr.net/npm/threejs-components@0.0.19/build/cursors/tubes1.min.js";
        // eslint-disable-next-line @typescript-eslint/ban-ts-comment
        // @ts-ignore Next.js browser ESM CDN import
        const mod = await import(/* webpackIgnore: true */ moduleUrl);
        const TubesCursor = mod.default as (
          canvas: HTMLCanvasElement,
          opts: Record<string, unknown>
        ) => TubesInstance;

        if (!mounted || !canvasRef.current) return;

        const app = TubesCursor(canvasRef.current, {
          tubes: {
            colors: ["#3B82F6", "#10B981", "#6366F1"],
            lights: {
              intensity: lightsIntensity,
              colors: ["#60A5FA", "#34D399", "#818CF8", "#38BDF8"],
            },
          },
        });

        tubesRef.current = app;
        setIsLoaded(true);

        cleanup = () => {
          tubesRef.current?.dispose?.();
          tubesRef.current = null;
        };
      } catch (error) {
        console.error("Failed to load TubesCursor:", error);
      }
    };

    initTubes();

    return () => {
      mounted = false;
      cleanup?.();
    };
  }, [lightsIntensity]);

  const handleClick = (e: React.MouseEvent<HTMLDivElement>) => {
    if (!enableClickInteraction || !tubesRef.current) return;
    const target = e.target as HTMLElement | null;
    if (
      target?.closest(
        "button, a, input, textarea, select, label, form, [role='button'], [role='option'], .supply-card, [data-no-tubes-click]"
      )
    ) {
      return;
    }
    tubesRef.current.tubes.setColors(randomColors(3));
    tubesRef.current.tubes.setLightsColors(randomColors(4));
  };

  return (
    <div
      className={cn(
        "relative min-h-screen w-full overflow-x-clip bg-[#050A18] text-white",
        className
      )}
      onClick={handleClick}
    >
      {/* Subtle radial fallback glow while WebGL initializes */}
      <div
        aria-hidden="true"
        className="pointer-events-none fixed inset-0 z-0 bg-[radial-gradient(ellipse_at_top,_rgba(29,92,230,0.22),_rgba(5,10,24,0.95)_65%)]"
      />

      <canvas
        ref={canvasRef}
        className={cn(
          "fixed inset-0 z-0 block h-full w-full transition-opacity duration-700",
          isLoaded ? canvasClassName || "opacity-100" : "opacity-0"
        )}
        style={{ touchAction: "none" }}
      />

      {/* Interactive Overlay Content */}
      <motion.div
        initial={{ opacity: 0, y: 8 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.4, ease: "easeOut" }}
        className="pointer-events-none relative z-10 min-h-screen w-full"
      >
        {children}
      </motion.div>
    </div>
  );
}

export default TubesBackground;
