"use client";

import { cn } from "@/lib/utils";
import { useState, type ReactNode } from "react";

export interface GradientBackgroundProps {
  className?: string;
  gradientClassName?: string;
  children?: ReactNode;
}

export const Component = ({
  className,
  gradientClassName,
  children,
}: GradientBackgroundProps = {}) => {
  const [count] = useState(0);

  return (
    <div className={cn("min-h-screen w-full relative", className)} data-bg-layer={count}>
      <div
        aria-hidden="true"
        className={cn("pointer-events-none absolute inset-0 z-0", gradientClassName)}
        style={{
          background: "radial-gradient(125% 125% at 50% 10%, #fff 40%, #6366f1 100%)",
        }}
      />
      {children ? <div className="relative z-10">{children}</div> : null}
    </div>
  );
};

export const GradientBackground = Component;
