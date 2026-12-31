import { useContext, type ReactNode } from "react";
import { Link, useNavigate } from "react-router-dom";
import { BackStackContext } from "../hooks/useBackToClose";

/**
 * The browser's Back as a link: to the page this one was opened from, at the
 * place it was left. A page opened by its address has none: then it leads to
 * `to`, as does a click that opens a new tab.
 */
export default function BackLink({
  to,
  label,
  className,
  inMenu = false,
  children,
}: {
  to: string;
  /** Names the link when it leads to `to`; "Back" when it goes back. */
  label: string;
  className: string;
  /** An item of an open menu, whose own history entry Back takes along. */
  inMenu?: boolean;
  children: ReactNode;
}) {
  const navigate = useNavigate();
  const stack = useContext(BackStackContext);
  const name = stack?.canGoBack ? "Back" : label;
  return (
    <Link
      to={to}
      onClick={(e) => {
        if (e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey)
          return;
        if (!stack?.canGoBack) return;
        e.preventDefault();
        navigate(inMenu && stack.open ? -2 : -1);
      }}
      // Back asks by itself about what is typed (`useAskToDiscard`).
      data-back={stack?.canGoBack || undefined}
      aria-label={name}
      title={name}
      role={inMenu ? "menuitem" : undefined}
      className={className}
    >
      {children}
    </Link>
  );
}
