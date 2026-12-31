import { button } from "./buttons";

/**
 * The first thing Tab reaches, and only seen then: past the menu to what the
 * page is about (`data-skip-target`, or else all of <main>).
 */
export default function SkipLink() {
  return (
    <a
      href="#content"
      onClick={(e) => {
        // Only the focus moves: no new address, and nothing more for Back.
        e.preventDefault();
        const target =
          document.querySelector<HTMLElement>("[data-skip-target]") ??
          document.getElementById("content");
        target?.focus({ preventScroll: true });
      }}
      className={`${button("primary")} fixed left-3 top-[calc(env(safe-area-inset-top)+0.5rem)] z-60 not-focus:-translate-y-[200%]`}
    >
      Skip to content
    </a>
  );
}
