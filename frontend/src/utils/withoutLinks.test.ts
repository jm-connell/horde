import { describe, expect, it } from "vitest";
import { withoutLinks } from "./withoutLinks";

describe("withoutLinks", () => {
  it("takes the addresses out of a description, and lines that only name one", () => {
    expect(
      withoutLinks(
        [
          "The official video. More at https://example.com/a, and it is great.",
          "",
          "Subscribe to the official YouTube channel: https://RickAstley.lnk.to/YTSubID",
          "Instagram: https://instagram.com/x",
          "Merch ► shop.example.com",
          "Mail somebody@example.com",
          "youtu.be/dQw4w9WgXcQ",
          "",
          "Directed by Simon West (https://example.com) in 1.5 days, e.g. at 0:42.",
        ].join("\n")
      )
    ).toBe(
      [
        "The official video. More at, and it is great.",
        "",
        "Directed by Simon West in 1.5 days, e.g. at 0:42.",
      ].join("\n")
    );
  });

  it("leaves text without addresses as it is", () => {
    const text = "0:00  Intro\n1:20 and/or 3.5 mm... Dr. Who v1.2\n\n\n\nEnd";
    expect(withoutLinks(text)).toBe(text.replace("\n\n\n\n", "\n\n"));
  });
});
