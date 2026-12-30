import { describe, expect, it } from "vitest";
import {
  CUSTOM_CSS_MAX_CHARS,
  cssMissesBase,
  isCustomCssEnabled,
  normalizeCustomCss,
  pageIdFromPath,
  sanitizeCustomCss,
  stripRemoteCss,
} from "./customCss";
import { spliceCorpus } from "./customCssCorpus";
import corpus from "./customCssSanitize.corpus.json";
import vectors from "./customCssSanitize.vectors.json";

describe("normalizeCustomCss", () => {
  it("keeps ordinary CSS and rejects non-strings", () => {
    expect(normalizeCustomCss(":root { --accent: 1 2 3; }")).toBe(
      ":root { --accent: 1 2 3; }"
    );
    expect(normalizeCustomCss(undefined)).toBe("");
    expect(normalizeCustomCss(12)).toBe("");
  });

  it("strips NUL bytes and caps length", () => {
    expect(normalizeCustomCss("a\0b")).toBe("ab");
    const huge = "x".repeat(CUSTOM_CSS_MAX_CHARS + 50);
    expect(normalizeCustomCss(huge).length).toBe(CUSTOM_CSS_MAX_CHARS);
  });
});

describe("cssMissesBase", () => {
  it("finds an address of Horde's own that leaves the base path out", () => {
    const at = (address: string) => `a { background: ${address}; }`;
    for (const bad of ["url(/api/backgrounds/1)", "URL( '/api/fonts/2' )"])
      expect(cssMissesBase(at(bad), "/horde")).toBe(true);
    for (const good of [
      "url(/horde/api/backgrounds/1)",
      'url("data:image/png;base64,/9j/")',
      "rgb(1 2 3 / 0.5)",
    ])
      expect(cssMissesBase(at(good), "/horde")).toBe(false);
    expect(cssMissesBase(at("url(/api/backgrounds/1)"), "")).toBe(false);
  });
});

describe("isCustomCssEnabled", () => {
  it("honors an explicit boolean", () => {
    expect(isCustomCssEnabled(true, "")).toBe(true);
    expect(isCustomCssEnabled(false, "body { color: red; }")).toBe(false);
  });

  it("treats missing flag as on when CSS is already saved", () => {
    expect(isCustomCssEnabled(undefined, "body { color: red; }")).toBe(true);
    expect(isCustomCssEnabled(undefined, "   ")).toBe(false);
    expect(isCustomCssEnabled(undefined, "")).toBe(false);
  });
});

describe("sanitizeCustomCss", () => {
  it("neutralizes style-tag breakout", () => {
    expect(sanitizeCustomCss("body{}</style><script>alert(1)</script>")).toBe(
      "body{}<\\/style><script>alert(1)</script>"
    );
    expect(sanitizeCustomCss("</STYLE>")).toBe("<\\/STYLE>");
  });
});

describe("pageIdFromPath", () => {
  it("maps routes to stable data-page ids", () => {
    expect(pageIdFromPath("/")).toBe("home");
    expect(pageIdFromPath("/watch/12")).toBe("watch");
    expect(pageIdFromPath("/watch")).toBe("watch");
    expect(pageIdFromPath("/settings")).toBe("settings");
    expect(pageIdFromPath("/playlists")).toBe("playlists");
    expect(pageIdFromPath("/playlists/abc")).toBe("playlists");
    expect(pageIdFromPath("/history")).toBe("history");
    expect(pageIdFromPath("/download")).toBe("download");
    expect(pageIdFromPath("/import")).toBe("import");
    expect(pageIdFromPath("/review")).toBe("import");
    expect(pageIdFromPath("/nope")).toBe("other");
  });
});

describe("stripRemoteCss", () => {
  // The same vectors run against the server implementation in
  // backend/tests/test_css_sanitize.py.
  for (const vector of vectors) {
    it(vector.name, () => {
      expect(stripRemoteCss(vector.input)).toBe(vector.output);
    });
  }

  it("is idempotent on the vectors", () => {
    for (const vector of vectors) {
      const once = stripRemoteCss(vector.input);
      expect(stripRemoteCss(once), vector.name).toBe(once);
    }
  });

  it("is idempotent on generated inputs", () => {
    // Same splice corpus as backend/tests/test_css_sanitize.py (see
    // customCssCorpus.ts); e2e/custom-css-network.spec.ts loads these inputs
    // in Chromium and checks that none reaches another host.
    for (const css of spliceCorpus(corpus, 3000)) {
      const once = stripRemoteCss(css);
      expect(stripRemoteCss(once), JSON.stringify(css)).toBe(once);
    }
  });

  it("is applied by sanitizeCustomCss together with the style-tag guard", () => {
    expect(
      sanitizeCustomCss("@import 'x';a{background:url(//e.test/x)}</style>")
    ).toBe("a{background:none}<\\/style>");
  });
});
