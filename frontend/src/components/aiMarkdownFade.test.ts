import { createElement, isValidElement, type ReactNode } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import AiMarkdown from "./AiMarkdown";
import {
  fadeText,
  partFade,
  recordShown,
  SETTLE_MS,
  settleShown,
  STREAM_FADE,
} from "./aiMarkdownFade";

/** Each node as text, a fading span marked `~text~` with its key. */
function describeNodes(nodes: ReactNode[]): string[] {
  return nodes.map((n) => {
    if (!isValidElement<{ className: string; children: string }>(n))
      return String(n);
    expect(n.props.className).toBe(STREAM_FADE);
    return `${n.key}:~${n.props.children}~`;
  });
}

describe("stream fade", () => {
  it("fades a new block as a whole and nothing inside it", () => {
    expect(partFade(new Map(), "p-0", "Open Settings")).toEqual({
      element: true,
      starts: [],
    });
  });

  it("fades only the text added to a block already showing", () => {
    const first = recordShown(new Map(), [["p-0", "Open Settings"]], 0);
    expect(partFade(first, "p-0", "Open Settings and pick")).toEqual({
      element: true, // its own fade is not over yet
      starts: [13],
    });
    const second = recordShown(first, [["p-0", "Open Settings and pick"]], 100);
    // The earlier arrival keeps its span (and its running fade).
    expect(partFade(second, "p-0", "Open Settings and pick a theme")).toEqual({
      element: true,
      starts: [13, 22],
    });
    // Later the block and the older arrival are done; only the newest fades.
    const later = 100 + SETTLE_MS;
    const third = recordShown(
      second,
      [["p-0", "Open Settings and pick a theme"]],
      later
    );
    expect(partFade(third, "p-0", "Open Settings and pick a theme")).toEqual({
      element: false,
      starts: [22],
    });
  });

  it("fades new blocks and list items, not the ones already settled", () => {
    const shown = settleShown(
      recordShown(new Map(), [["p-0", "Pick one:"]], 0)
    );
    expect(partFade(shown, "p-0", "Pick one:")).toEqual({
      element: false,
      starts: [],
    });
    expect(partFade(shown, "ul-1-0", "Dark")).toEqual({
      element: true,
      starts: [],
    });
  });

  it("does not fade text again when the final message rewrites it", () => {
    // A channel answer's markers are renumbered when it is done.
    const shown = settleShown(
      recordShown(new Map(), [["p-0", "Kilns need venting [12] and care."]], 0)
    );
    expect(
      partFade(shown, "p-0", "Kilns need venting [1] and care.").starts
    ).toEqual([]);
  });

  it("wraps new text in spans keyed by where it starts", () => {
    expect(describeNodes(fadeText("Open Settings", 0, []))).toEqual([
      "Open Settings",
    ]);
    expect(describeNodes(fadeText("Open Settings and pick", 0, [13]))).toEqual([
      "Open Settings",
      "f-13:~ and pick~",
    ]);
    // The span from 13 keeps its key and text as more arrives.
    expect(
      describeNodes(fadeText("Open Settings and pick a theme", 0, [13, 22]))
    ).toEqual(["Open Settings", "f-13:~ and pick~", "f-22:~ a theme~"]);
    // Text inside bold starts at an offset in its block.
    expect(describeNodes(fadeText("Appearance", 7, [11]))).toEqual([
      "Appe",
      "f-11:~arance~",
    ]);
    expect(describeNodes(fadeText("Appearance", 7, [3]))).toEqual([
      "f-7:~Appearance~",
    ]);
  });

  it("adds no fade markup to text that is not streaming", () => {
    const text = "Open **Settings**:\n\n- Dark\n- Light";
    expect(
      renderToStaticMarkup(createElement(AiMarkdown, { text }))
    ).not.toContain(STREAM_FADE);
    const streaming = renderToStaticMarkup(
      createElement(AiMarkdown, { text, streaming: true })
    );
    // A first render of a streaming reply: every block is new.
    expect(streaming.match(new RegExp(STREAM_FADE, "g"))).toHaveLength(3);
    expect(streaming).not.toContain("<span");
  });
});
