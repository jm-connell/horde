/**
 * The one Node API the unit tests use (Vitest runs them in Node): reading a
 * source file such as index.css, whose values a test checks. The app has no
 * Node typings, so this declares just that.
 */
declare module "node:fs" {
  export function readFileSync(path: URL, encoding: "utf8"): string;
}
