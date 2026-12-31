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
          "Follow Rick Astley: ",
          "Facebook: https://RickAstley.lnk.to/FBFollowID",
          "Twitter: https://RickAstley.lnk.to/TwitterID",
          "",
          "Lyrics:",
          "We’re no strangers to love",
          "Directed by Simon West (https://example.com) in 1.5 days, e.g. at 0:42.",
        ].join("\n")
      )
    ).toBe(
      [
        "The official video. More at, and it is great.",
        "",
        "Lyrics:",
        "We’re no strangers to love",
        "Directed by Simon West in 1.5 days, e.g. at 0:42.",
      ].join("\n")
    );
  });

  it("keeps what was said beside an address, and knows the less common ones", () => {
    expect(withoutLinks("I love it! https://site.com ❤️")).toBe(
      "I love it! ❤️"
    );
    for (const address of [
      "example.xyz",
      "mastodon.social/@me",
      "mail@example.dev",
      "https://t.co/x",
      "linktr.ee/me",
      "example.com:8080/a",
    ])
      expect(withoutLinks(`Find it at ${address}.`)).toBe("Find it at.");
  });

  it("leaves text without addresses as it is", () => {
    const text =
      "0:00  Intro\n1:20 and/or 3.5 mm... Dr. Who v1.2\nRunning Node.js/npm in the terminal, e.g. main.py. Done.it works\n\n\n\nEnd";
    expect(withoutLinks(text)).toBe(text.replace("\n\n\n\n", "\n\n"));
  });
});
