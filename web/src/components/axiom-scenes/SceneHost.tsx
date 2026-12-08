import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";

export interface SceneFrame {
  now: number;
  delta: number;
  reduced: boolean;
}

export interface SceneInstance {
  frame: (frame: SceneFrame) => boolean | void;
  resize: (width: number, height: number) => void;
  dispose: () => void;
}

export interface SceneContext<Options> {
  canvas: HTMLCanvasElement;
  host: HTMLDivElement;
  current: () => Options;
  invalidate: () => void;
}

export type SceneModule<Options> = {
  buildScene: (context: SceneContext<Options>) => SceneInstance;
};

interface SceneHostProps<Options> {
  label: string;
  options: Options;
  load: () => Promise<SceneModule<Options>>;
  kind: "core" | "twin" | "landscape";
  fallback?: ReactNode;
  children?: ReactNode;
}

export function SceneHost<Options>({ label, options, load, kind, fallback, children }: SceneHostProps<Options>) {
  const hostRef = useRef<HTMLDivElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const latest = useRef(options);
  const refresh = useRef<() => void>(undefined);
  const [status, setStatus] = useState<"pending" | "ready" | "unavailable">("pending");

  useLayoutEffect(() => {
    latest.current = options;
    refresh.current?.();
  }, [options]);

  useEffect(() => {
    const host = hostRef.current;
    const canvas = canvasRef.current;
    if (!host || !canvas) return;
    let instance: SceneInstance | undefined;
    let disposed = false;
    let started = false;
    let lost = false;
    let onscreen = false;
    let request: number | undefined;
    let previous = 0;
    const motion = window.matchMedia?.("(prefers-reduced-motion: reduce)");

    function draw(now: number) {
      request = undefined;
      if (!instance || !onscreen || lost || document.hidden) return;
      const animating = instance.frame({ now, delta: previous ? Math.min(0.05, (now - previous) / 1000) : 0, reduced: motion?.matches ?? false });
      previous = now;
      if (animating && !motion?.matches) invalidate();
    }

    function invalidate() {
      if (instance && onscreen && !lost && !document.hidden && request === undefined) request = requestAnimationFrame(draw);
    }

    function stop() {
      if (request !== undefined) cancelAnimationFrame(request);
      previous = 0;
      request = undefined;
    }

    function resize() {
      if (!host || !instance) return;
      const { clientWidth: width, clientHeight: height } = host;
      if (width > 0 && height > 0) instance.resize(width, height);
      invalidate();
    }

    async function start() {
      if (started || disposed || !host || !canvas) return;
      started = true;
      try {
        const module = await load();
        if (disposed) return;
        instance = module.buildScene({ canvas, host, current: () => latest.current, invalidate });
        resize();
        setStatus("ready");
      } catch (error) {
        if (!disposed) {
          if (import.meta.env.DEV) console.warn(`Axiom ${kind} scene could not start.`, error);
          setStatus("unavailable");
        }
      }
    }

    function onVisibility() {
      if (document.hidden) stop();
      else invalidate();
    }

    function onContextLost(event: Event) {
      event.preventDefault();
      lost = true;
      stop();
      setStatus("unavailable");
    }

    function onContextRestored() {
      lost = false;
      setStatus("ready");
      resize();
    }

    refresh.current = invalidate;
    const near = typeof IntersectionObserver === "undefined" ? undefined : new IntersectionObserver(([entry]) => {
      if (entry.isIntersecting) {
        near?.disconnect();
        void start();
      }
    }, { rootMargin: "160px" });
    const visible = typeof IntersectionObserver === "undefined" ? undefined : new IntersectionObserver(([entry]) => {
      onscreen = entry.isIntersecting;
      if (onscreen) invalidate();
      else stop();
    });
    const size = typeof ResizeObserver === "undefined" ? undefined : new ResizeObserver(resize);
    size?.observe(host);
    visible?.observe(host);
    near?.observe(host);
    if (!near) void start();
    if (!visible) onscreen = true;
    document.addEventListener("visibilitychange", onVisibility);
    motion?.addEventListener("change", invalidate);
    window.addEventListener("resize", resize);
    canvas.addEventListener("webglcontextlost", onContextLost);
    canvas.addEventListener("webglcontextrestored", onContextRestored);

    return () => {
      disposed = true;
      stop();
      refresh.current = undefined;
      near?.disconnect();
      visible?.disconnect();
      size?.disconnect();
      document.removeEventListener("visibilitychange", onVisibility);
      motion?.removeEventListener("change", invalidate);
      window.removeEventListener("resize", resize);
      canvas.removeEventListener("webglcontextlost", onContextLost);
      canvas.removeEventListener("webglcontextrestored", onContextRestored);
      instance?.dispose();
    };
  }, [kind, load]);

  return <div ref={hostRef} className={`ax-scene ax-scene--${kind}`} data-webgl={status} role="group" aria-label={label}>
    <canvas ref={canvasRef} className="ax-scene-canvas" aria-hidden="true" />
    {status !== "ready" && fallback && <div className="ax-scene-fallback">{fallback}</div>}
    {children}
  </div>;
}
