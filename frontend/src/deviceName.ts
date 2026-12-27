/** What to call the device in use where a video can be saved to it. */
export function deviceName(): "This phone" | "This tablet" | "This computer" {
  if (!window.matchMedia("(pointer: coarse)").matches) return "This computer";
  return Math.min(window.screen.width, window.screen.height) < 600
    ? "This phone"
    : "This tablet";
}
