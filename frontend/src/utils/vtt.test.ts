import { describe, expect, it } from "vitest";
import {
  CAPTION_LINGER_SEC,
  findCaptionLineIndex,
  nativeCues,
  parseVttLines,
  parseVttTimestamp,
  revealedWordCount,
  shouldHoldCaption,
} from "./vtt";

describe("nativeCues", () => {
  it("shows only the line being spoken, a word at a time", () => {
    // YouTube's automatic captions: the line before scrolls up above the new one.
    const lines = parseVttLines(`WEBVTT

00:00:00.000 --> 00:00:02.000
 
They're<00:00:01.000><c> all</c><00:00:01.500><c> &amp;</c>

00:00:02.000 --> 00:00:02.010
They're all &amp;
 

00:00:02.010 --> 00:00:04.000
They're all &amp;
now<00:00:03.000><c> gone</c>
`);
    expect(nativeCues(lines)).toEqual([
      { startSec: 0, endSec: 1, text: "They're<c.later> all &amp;</c>" },
      { startSec: 1, endSec: 1.5, text: "They're all<c.later> &amp;</c>" },
      { startSec: 1.5, endSec: 2.01, text: "They're all &amp;" },
      { startSec: 2.01, endSec: 3, text: "now<c.later> gone</c>" },
      { startSec: 3, endSec: 4, text: "now gone" },
    ]);
  });

  it("keeps a written caption whole", () => {
    const lines = parseVttLines(
      "WEBVTT\n\n00:00:01.000 --> 00:00:03.000\nHello there"
    );
    expect(nativeCues(lines)).toEqual([
      { startSec: 1, endSec: 3, text: "Hello there" },
    ]);
  });
});

describe("vtt", () => {
  it("parses timestamps", () => {
    expect(parseVttTimestamp("00:01:02.500")).toBe(62.5);
  });

  it("parses simple cues and finds active line", () => {
    const vtt = `WEBVTT

00:00:01.000 --> 00:00:03.000
Hello world

00:00:03.000 --> 00:00:05.000
Second line
`;
    const lines = parseVttLines(vtt);
    expect(lines).toHaveLength(2);
    expect(lines[0].text).toBe("Hello world");
    expect(findCaptionLineIndex(lines, 2)).toBe(0);
    expect(findCaptionLineIndex(lines, 4)).toBe(1);
    expect(findCaptionLineIndex(lines, 0.5)).toBe(-1);
  });

  it("decodes HTML and leftover YouTube entities", () => {
    const vtt = `WEBVTT

00:00:01.000 --> 00:00:03.000
Hello&nbsp;world &gt;&gt; &nsps speaker

00:00:03.000 --> 00:00:05.000
Tom &amp; Jerry &#39;s &amp;nbsp;cue
`;
    const lines = parseVttLines(vtt);
    expect(lines).toHaveLength(2);
    expect(lines[0].text).toBe("Hello world >> speaker");
    expect(lines[1].text).toBe("Tom & Jerry 's cue");
  });

  it("merges duplicate rollup cues instead of leaving a coverage hole", () => {
    const vtt = `WEBVTT

00:00:01.000 --> 00:00:02.000
Hello

00:00:02.000 --> 00:00:04.000
Hello

00:00:04.200 --> 00:00:06.000
World
`;
    const lines = parseVttLines(vtt);
    expect(lines).toHaveLength(2);
    expect(lines[0].text).toBe("Hello");
    expect(lines[0].endSec).toBe(4.2);
    expect(findCaptionLineIndex(lines, 3)).toBe(0);
    expect(findCaptionLineIndex(lines, 4.1)).toBe(0);
  });

  it("does not clip overlapping cues, and finds the earlier line after a short later cue ends", () => {
    const vtt = `WEBVTT

00:00:01.000 --> 00:00:05.000
Hello world

00:00:02.000 --> 00:00:02.400
insert
`;
    const lines = parseVttLines(vtt);
    expect(lines[0].endSec).toBe(5);
    expect(findCaptionLineIndex(lines, 2.2)).toBe(1);
    expect(findCaptionLineIndex(lines, 3)).toBe(0);
  });

  it("holds the previous line through a short gap until the next cue", () => {
    const lines = parseVttLines(`WEBVTT

00:00:01.000 --> 00:00:02.000
Hello

00:00:03.000 --> 00:00:04.000
World
`);
    expect(shouldHoldCaption(lines, 0, 2.3)).toBe(true);
    expect(shouldHoldCaption(lines, 0, 2.95)).toBe(false);
    expect(shouldHoldCaption(lines, 0, 0.5)).toBe(false);
  });

  it("reveals the first word at cue start even if karaoke tags are slightly later", () => {
    const lines = parseVttLines(`WEBVTT

00:00:01.000 --> 00:00:03.000
<00:00:01.200><c>Hello</c> <00:00:01.500><c>world</c>
`);
    expect(revealedWordCount(lines[0], 1.05)).toBe(1);
    expect(revealedWordCount(lines[0], 1.4)).toBe(1);
    expect(revealedWordCount(lines[0], 1.6)).toBe(2);
  });

  it("clears an auto caption line a moment after its last word, through silence", () => {
    const lines = parseVttLines(`WEBVTT

00:00:01.000 --> 00:01:00.000
<00:00:01.000><c>Look</c> <00:00:01.400><c>at</c> <00:00:01.800><c>this</c>

00:01:00.000 --> 00:01:02.000
<00:01:00.000><c>Back</c>
`);
    expect(lines[0].endSec).toBeCloseTo(1.8 + CAPTION_LINGER_SEC);
    expect(findCaptionLineIndex(lines, 2)).toBe(0);
    expect(findCaptionLineIndex(lines, 10)).toBe(-1);
    expect(shouldHoldCaption(lines, 0, 10)).toBe(false);
    expect(findCaptionLineIndex(lines, 60.5)).toBe(1);
  });

  it("keeps a manual cue up for its whole span", () => {
    const lines = parseVttLines(`WEBVTT

00:00:01.000 --> 00:00:09.000
A long subtitle the author meant to stay up
`);
    expect(lines[0].endSec).toBe(9);
  });

  it("shows auto-caption words said again after a pause", () => {
    const lines = parseVttLines(`WEBVTT

00:00:10.000 --> 00:00:20.000
<00:00:10.000><c>yeah</c>

00:00:20.000 --> 00:00:22.000
<00:00:20.000><c>yeah</c>
`);
    expect(lines).toHaveLength(2);
    expect(findCaptionLineIndex(lines, 15)).toBe(-1);
    expect(findCaptionLineIndex(lines, 20.5)).toBe(1);
  });
});
