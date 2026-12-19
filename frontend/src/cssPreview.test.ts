import { describe, expect, it } from "vitest";
import { appendCss } from "./cssPreview";
import { CUSTOM_CSS_MAX_CHARS } from "./customCss";

describe("appendCss", () => {
  it("starts the stylesheet when nothing is saved", () => {
    expect(appendCss("", "  .ui-card { border-radius: 2rem; }  ")).toBe(
      ".ui-card { border-radius: 2rem; }\n"
    );
    expect(appendCss("  \n", "a{}")).toBe("a{}\n");
  });

  it("adds after the saved CSS, one blank line apart", () => {
    expect(appendCss("b{}\n\n  ", "\na{}\n")).toBe("b{}\n\na{}\n");
  });

  it("refuses a result longer than the custom CSS limit", () => {
    // Alone: the addition and its newline.
    expect(appendCss("", "x".repeat(CUSTOM_CSS_MAX_CHARS - 1))).toHaveLength(
      CUSTOM_CSS_MAX_CHARS
    );
    expect(appendCss("", "x".repeat(CUSTOM_CSS_MAX_CHARS))).toBeNull();
    // After "b{}": the blank line between counts too.
    const room = CUSTOM_CSS_MAX_CHARS - "b{}\n\n\n".length;
    expect(appendCss("b{}", "x".repeat(room))).toHaveLength(
      CUSTOM_CSS_MAX_CHARS
    );
    expect(appendCss("b{}", "x".repeat(room + 1))).toBeNull();
  });
});
