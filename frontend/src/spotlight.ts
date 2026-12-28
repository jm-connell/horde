/**
 * The Spotlight hover motion: one document listener tells the card under
 * the mouse where the pointer is (`--spotlight-x` / `--spotlight-y`, from its
 * top-left corner), and index.css lights the card's edge there. Touch and pen
 * are ignored, and so is everything while another hover motion is chosen
 * (reduced motion turns hover motion off in `applyMotionPrefs`).
 */
export function startSpotlight(): void {
  document.addEventListener(
    "pointermove",
    (e) => {
      if (
        e.pointerType !== "mouse" ||
        document.documentElement.dataset.hoverMotion !== "spotlight" ||
        !(e.target instanceof Element)
      ) {
        return;
      }
      const card =
        e.target.closest<HTMLElement>(".ui-card") ??
        // Over a button laid on the card from outside it.
        e.target
          .closest(".ui-card-hover-area")
          ?.querySelector<HTMLElement>(".ui-card");
      if (!card) return;
      const box = card.getBoundingClientRect();
      card.style.setProperty("--spotlight-x", `${e.clientX - box.left}px`);
      card.style.setProperty("--spotlight-y", `${e.clientY - box.top}px`);
    },
    { passive: true }
  );
}
