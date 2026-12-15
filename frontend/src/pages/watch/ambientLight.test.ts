import { describe, expect, it } from "vitest";
import { isLightInk } from "./ambientLight";

describe("isLightInk", () => {
  it("tells the light themes from the dark ones", () => {
    expect(isLightInk("250 250 250")).toBe(true); // light
    expect(isLightInk(" 245 240 232 ")).toBe(true); // mocha
    expect(isLightInk("8 9 12")).toBe(false); // default
    expect(isLightInk("36 41 51")).toBe(false); // slate
  });

  it("splits custom colors where dark text starts to read better", () => {
    expect(isLightInk("160 160 160")).toBe(true);
    expect(isLightInk("100 100 100")).toBe(false);
  });

  it("treats a missing or garbled value as dark", () => {
    expect(isLightInk("")).toBe(false);
    expect(isLightInk("#fafafa")).toBe(false);
    expect(isLightInk("250 250")).toBe(false);
  });
});
