import { describe, expect, it } from "vitest";
import {
  LOADING_STYLES,
  LOADING_STYLE_OPTIONS,
  isLoadingStyle,
  normalizeLoadingStyle,
} from "./loadingStyles";

describe("loading styles", () => {
  it("offers one option per style, in the Settings order", () => {
    expect(LOADING_STYLE_OPTIONS.map((o) => o.value)).toEqual([
      ...LOADING_STYLES,
    ]);
    for (const option of LOADING_STYLE_OPTIONS)
      expect(option.description).not.toBe("");
  });
});

// Kept styles and the renamed or removed ones are covered through
// normalizeSettings in hooks/settings/migrations.test.ts.
describe("normalizeLoadingStyle", () => {
  it.each([
    "",
    "Spinner",
    "nope",
    "toString",
    "__proto__",
    undefined,
    null,
    3,
    true,
    {},
    ["spinner"],
  ])("falls back to dots for %j", (value) => {
    expect(isLoadingStyle(value)).toBe(false);
    expect(normalizeLoadingStyle(value)).toBe("dots");
  });
});
