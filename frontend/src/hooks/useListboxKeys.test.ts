import { describe, expect, it } from "vitest";
import { listboxKeyTarget, typeaheadIndex } from "./useListboxKeys";

describe("listboxKeyTarget", () => {
  it("moves one option with the arrows and stops at the ends", () => {
    expect(listboxKeyTarget("ArrowDown", 0, 3, false)).toBe(1);
    expect(listboxKeyTarget("ArrowDown", 2, 3, false)).toBe(2);
    expect(listboxKeyTarget("ArrowUp", 1, 3, false)).toBe(0);
    expect(listboxKeyTarget("ArrowUp", 0, 3, false)).toBe(0);
  });

  it("starts from the first option when nothing is highlighted", () => {
    expect(listboxKeyTarget("ArrowDown", -1, 3, false)).toBe(0);
    expect(listboxKeyTarget("ArrowUp", -1, 3, false)).toBe(0);
  });

  it("pulls a highlight left past a shorter list back inside it", () => {
    expect(listboxKeyTarget("ArrowUp", 9, 3, false)).toBe(2);
    expect(listboxKeyTarget("ArrowDown", 9, 3, false)).toBe(2);
  });

  it("jumps to the ends with Home and End unless the keys edit text", () => {
    expect(listboxKeyTarget("Home", 2, 3, false)).toBe(0);
    expect(listboxKeyTarget("End", 0, 3, false)).toBe(2);
    expect(listboxKeyTarget("Home", 2, 3, true)).toBeNull();
    expect(listboxKeyTarget("End", 0, 3, true)).toBeNull();
  });

  it("leaves other keys, and an empty list, alone", () => {
    expect(listboxKeyTarget("Enter", 0, 3, false)).toBeNull();
    expect(listboxKeyTarget("a", 0, 3, false)).toBeNull();
    expect(listboxKeyTarget("ArrowDown", 0, 0, false)).toBeNull();
  });
});

describe("typeaheadIndex", () => {
  const labels = [
    "Recently added",
    "Publish date",
    "Title",
    "Duration",
    "Random",
  ];

  it("finds the next option starting with a letter, ignoring case", () => {
    expect(typeaheadIndex(labels, "t", 0)).toBe(2);
    expect(typeaheadIndex(labels, "D", 0)).toBe(3);
  });

  it("steps through the options sharing a letter when it is typed again", () => {
    expect(typeaheadIndex(labels, "r", 0)).toBe(4);
    expect(typeaheadIndex(labels, "rr", 4)).toBe(0);
  });

  it("keeps the current option while a longer prefix still matches it", () => {
    expect(typeaheadIndex(labels, "ti", 2)).toBe(2);
    expect(typeaheadIndex(labels, "pu", 0)).toBe(1);
  });

  it("returns -1 when no option starts with the text", () => {
    expect(typeaheadIndex(labels, "x", 0)).toBe(-1);
    expect(typeaheadIndex([], "a", -1)).toBe(-1);
  });
});
