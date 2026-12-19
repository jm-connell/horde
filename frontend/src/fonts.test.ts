import { describe, expect, it } from "vitest";
import {
  labelFromFilename,
  normalizeCustomFonts,
  normalizeUiFont,
  parseCustomFontInput,
  type SavedCustomFont,
} from "./fonts";

const GOOGLE = "https://fonts.googleapis.com/css2";

describe("normalizeCustomFonts", () => {
  it("is empty for anything but a list", () => {
    expect(normalizeCustomFonts(undefined)).toEqual([]);
    expect(normalizeCustomFonts("cf_1")).toEqual([]);
    expect(normalizeCustomFonts({ id: "cf_1" })).toEqual([]);
  });

  it("keeps well-formed fonts and trims their names", () => {
    expect(
      normalizeCustomFonts([
        { id: "cf_file", name: "  Mine  ", source: "file", url: 5 },
        { id: "cf-url", name: "Fira Code", source: "url", url: "Fira Code" },
      ])
    ).toEqual([
      { id: "cf_file", name: "Mine", source: "file" },
      { id: "cf-url", name: "Fira Code", source: "url", url: "Fira Code" },
    ]);
  });

  it("drops entries whose id could not name a font file or style", () => {
    // The id goes into /api/fonts/<id> and the font-face family name.
    const font = { name: "X", source: "file" };
    expect(
      normalizeCustomFonts([
        null,
        "cf_1",
        { ...font, id: "has space" },
        { ...font, id: "../etc" },
        { ...font, id: 'q"uote' },
        { ...font, id: "" },
        { ...font, id: 7 },
      ])
    ).toEqual([]);
  });

  it("drops an entry that would shadow a built-in font", () => {
    expect(
      normalizeCustomFonts([
        { id: "roboto", name: "Not Roboto", source: "file" },
        { id: "custom", name: "Sentinel", source: "url" },
      ])
    ).toEqual([]);
  });

  it("drops entries without a name or with an unknown source", () => {
    expect(
      normalizeCustomFonts([
        { id: "cf_1", name: "   ", source: "url" },
        { id: "cf_2", source: "url" },
        { id: "cf_3", name: "X", source: "ftp" },
      ])
    ).toEqual([]);
  });

  it("cuts a long name and keeps at most 40 fonts", () => {
    const many = Array.from({ length: 50 }, (_, i) => ({
      id: `cf_${i}`,
      name: "n".repeat(100),
      source: "file",
    }));
    const kept = normalizeCustomFonts(many);
    expect(kept).toHaveLength(40);
    expect(kept[0].name).toHaveLength(64);
    expect(kept[39].id).toBe("cf_39");
  });
});

describe("normalizeUiFont", () => {
  const saved: SavedCustomFont[] = [
    { id: "cf_mine", name: "Mine", source: "file" },
  ];

  it("keeps a built-in font and a saved custom one", () => {
    expect(normalizeUiFont("roboto")).toBe("roboto");
    expect(normalizeUiFont("cf_mine", saved)).toBe("cf_mine");
  });

  it("falls back to the default for a custom font that is gone, and for junk", () => {
    expect(normalizeUiFont("cf_gone", saved)).toBe("default");
    expect(normalizeUiFont("cf_mine")).toBe("default");
    expect(normalizeUiFont("")).toBe("default");
    expect(normalizeUiFont(undefined)).toBe("default");
    expect(normalizeUiFont(3)).toBe("default");
  });
});

describe("parseCustomFontInput", () => {
  it("reads the family out of a Google Fonts stylesheet link", () => {
    const url = `${GOOGLE}?family=Open+Sans:wght@400;700&display=swap`;
    expect(parseCustomFontInput(`  ${url} `)).toEqual({
      cssUrl: url,
      family: "Open Sans",
    });
  });

  it("keeps a stylesheet link without a family, with no name", () => {
    const url = `${GOOGLE}?display=swap`;
    expect(parseCustomFontInput(url)).toEqual({ cssUrl: url, family: null });
  });

  it("turns a specimen page into its stylesheet", () => {
    expect(
      parseCustomFontInput(
        "https://fonts.google.com/specimen/Open+Sans?query=o"
      )
    ).toEqual({
      cssUrl: `${GOOGLE}?family=Open+Sans:wght@400;500;600;700&display=swap`,
      family: "Open Sans",
    });
  });

  it("takes a plain family name, with or without quotes", () => {
    const expected = {
      cssUrl: `${GOOGLE}?family=Fira+Code:wght@400;500;600;700&display=swap`,
      family: "Fira Code",
    };
    expect(parseCustomFontInput("Fira Code")).toEqual(expected);
    expect(parseCustomFontInput(`"Fira Code"`)).toEqual(expected);
  });

  it("has nothing for blank input", () => {
    const nothing = { cssUrl: null, family: null };
    expect(parseCustomFontInput("   ")).toEqual(nothing);
    expect(parseCustomFontInput(`""`)).toEqual(nothing);
  });
});

describe("labelFromFilename", () => {
  it("drops the extension and cuts a long name", () => {
    expect(labelFromFilename("My Font.woff2")).toBe("My Font");
    expect(labelFromFilename("archive.v2.ttf")).toBe("archive.v2");
    expect(labelFromFilename(`${"n".repeat(100)}.otf`)).toHaveLength(64);
  });

  it("keeps a name that is only an extension", () => {
    expect(labelFromFilename(".woff2")).toBe(".woff2");
  });
});
