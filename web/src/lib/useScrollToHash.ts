import { useEffect } from "react";
import { useLocation } from "react-router-dom";

/**
 * Deep links ("/decision#spend") into lazily loaded pages whose panels render after their data arrives: retry
 * for a short while until the target exists, then scroll it into view and move focus to it.
 */
export function useScrollToHash() {
  const { pathname, hash } = useLocation();
  useEffect(() => {
    if (!hash) {
      if (!navigator.userAgent.includes("jsdom")) window.scrollTo({ top: 0 });
      return;
    }
    const id = decodeURIComponent(hash.slice(1));
    let tries = 0;
    let timer: number | undefined;
    const attempt = () => {
      const el = document.getElementById(id);
      if (el) {
        el.scrollIntoView({ block: "start" });
        if (!el.hasAttribute("tabindex")) el.setAttribute("tabindex", "-1");
        el.focus({ preventScroll: true });
        return;
      }
      if (tries++ < 40) timer = window.setTimeout(attempt, 75);
    };
    attempt();
    return () => window.clearTimeout(timer);
  }, [pathname, hash]);
}
