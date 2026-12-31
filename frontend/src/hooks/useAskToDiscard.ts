import { useEffect, useRef } from "react";
import { useNavigate } from "react-router-dom";
import type { CloseLayer } from "../backStack";
import { withoutBase } from "../basePath";
import { useConfirm } from "../context/ConfirmContext";

/** The link of a click that opens another page of Horde in this tab. */
function linkOf(e: MouseEvent): HTMLAnchorElement | null {
  if (e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey)
    return null;
  const link = e.target instanceof Element ? e.target.closest("a") : null;
  if (!link?.href || link.download || link.dataset.back) return null;
  if (link.target && link.target !== "_self") return null;
  const { origin, pathname, search } = window.location;
  if (link.origin !== origin) return null;
  // A place on this page.
  if (link.pathname === pathname && link.search === search) return null;
  return link;
}

/**
 * What Back and Escape do to a form: close it, but not before asking when
 * something in it was changed. A link beside the form asks first too, and the
 * browser does when the tab is closed or loaded anew.
 */
export function useAskToDiscard(
  changed: boolean,
  /** `byLink`: a link beside the form was followed, which goes on by itself. */
  close: (byLink: boolean) => void
): CloseLayer {
  const confirm = useConfirm();
  const navigate = useNavigate();
  const ask = () =>
    confirm({
      title: "Discard your changes?",
      body: "They are not saved.",
      confirmLabel: "Discard",
      cancelLabel: "Keep editing",
      danger: true,
    });

  /** A link was let through. */
  const leaving = useRef(false);
  const leave = async (link: HTMLAnchorElement) => {
    const { pathname, search, hash } = link;
    if (!(await ask())) return;
    leaving.current = true;
    close(true);
    // The link itself, for what else it does; the menu it was in may be gone.
    if (link.isConnected) link.click();
    else navigate(withoutBase(pathname) + search + hash);
  };
  const leaveRef = useRef(leave);
  leaveRef.current = leave;
  useEffect(() => {
    if (!changed) return;
    leaving.current = false;
    const onClick = (e: MouseEvent) => {
      const link = leaving.current ? null : linkOf(e);
      if (!link) return;
      e.preventDefault();
      e.stopPropagation();
      void leaveRef.current(link);
    };
    const onUnload = (e: BeforeUnloadEvent) => e.preventDefault();
    // Before React sees the click.
    window.addEventListener("click", onClick, { capture: true });
    window.addEventListener("beforeunload", onUnload);
    return () => {
      window.removeEventListener("click", onClick, { capture: true });
      window.removeEventListener("beforeunload", onUnload);
    };
  }, [changed]);

  return () => {
    if (!changed) return close(false);
    void ask().then((discard) => {
      if (discard) close(false);
    });
    return false;
  };
}
