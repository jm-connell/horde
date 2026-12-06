import { describe, expect, it } from "vitest";
import {
  STREAM_WATCH_INTERVAL_MS,
  StreamWatchReporter,
  type WatchedStream,
} from "./useStreamWatchReporter";
import type { StreamWatchWrite } from "../types";

const A: WatchedStream = {
  url: "https://www.youtube.com/watch?v=aaaaaaaaaaa",
  title: "A",
  channel: "Chan",
  durationSec: 600,
};
const B: WatchedStream = { ...A, url: "https://youtu.be/bbbbbbbbbbb" };

const LIVE: WatchedStream = { ...B, live: true };

function reporter(beganLive: string | null = null) {
  const sent: StreamWatchWrite[] = [];
  const remembered: (string | null)[] = [];
  let now = 0;
  const r = new StreamWatchReporter(
    (p) => sent.push(p),
    () => now,
    beganLive,
    (url) => remembered.push(url)
  );
  return { r, sent, remembered, tick: (ms: number) => (now += ms) };
}

describe("StreamWatchReporter", () => {
  it("sends nothing for a stream opened and left", () => {
    const { r, sent } = reporter();
    r.report(A, 5);
    r.report(A, 12);
    r.flush();
    expect(sent).toEqual([]);
  });

  it("sends once it counts, then at most every interval", () => {
    const { r, sent, tick } = reporter();
    r.report(A, 20);
    expect(sent.map((p) => p.position_sec)).toEqual([20]);
    tick(10_000);
    r.report(A, 30);
    expect(sent).toHaveLength(1);
    tick(STREAM_WATCH_INTERVAL_MS);
    r.report(A, 60);
    expect(sent.map((p) => p.position_sec)).toEqual([20, 60]);
    expect(sent[1]).toMatchObject({ duration_sec: 600, finished: false });
  });

  it("flushes the previous stream when another starts", () => {
    const { r, sent } = reporter();
    r.report(A, 25);
    r.report(A, 40);
    r.report(B, 1);
    expect(sent.map((p) => [p.url, p.position_sec])).toEqual([
      [A.url, 25],
      [A.url, 40],
    ]);
  });

  it("records the end as finished, but never a live broadcast", () => {
    const { r, sent } = reporter();
    r.finish(A);
    r.report({ ...B, live: true }, 300);
    r.finish({ ...B, live: true });
    expect(sent).toEqual([
      expect.objectContaining({
        url: A.url,
        position_sec: 600,
        finished: true,
      }),
    ]);
  });

  it("marks a recording that plays on from a live broadcast", () => {
    const { r, sent, remembered } = reporter();
    r.report(LIVE, 5400);
    r.report(LIVE, 5460);
    expect(sent).toEqual([]);
    expect(r.beganLive(B.url)).toBe(true);
    // The broadcast ended and the page loaded its recording, from the start.
    r.report(B, 5);
    r.report(B, 25);
    r.finish(B);
    expect(sent.map((p) => [p.position_sec, p.finished, p.began_live])).toEqual(
      [
        [25, false, true],
        [600, true, true],
      ]
    );
    expect(remembered).toEqual([B.url]);
  });

  it("starts afresh once the stream was closed or another one played", () => {
    const { r, sent, remembered, tick } = reporter();
    r.report(LIVE, 5400);
    r.report(B, 25);
    r.end(B.url);
    // Opened again as the finished stream it is by now.
    tick(STREAM_WATCH_INTERVAL_MS);
    r.report(B, 40);
    r.end(B.url);
    // Another broadcast, live; then a stream plays, and its recording after.
    const other = { ...A, url: "https://youtu.be/ccccccccccc" };
    r.report({ ...other, live: true }, 5400);
    r.report(A, 30);
    r.report(other, 60);
    expect(sent.map((p) => [p.url, p.position_sec, p.began_live])).toEqual([
      [B.url, 25, true],
      [B.url, 40, false],
      [A.url, 30, false],
      [other.url, 60, false],
    ]);
    expect(remembered).toEqual([B.url, null, other.url, null]);
  });

  it("goes on with the live watch after a reload of its page", () => {
    const { r, sent, remembered } = reporter(B.url);
    // Nothing was playing yet: ending that leaves the stream as it was.
    r.end(undefined);
    r.report(B, 25);
    expect(sent.map((p) => p.began_live)).toEqual([true]);
    expect(remembered).toEqual([]);
  });

  it("does not mark a stream opened after it had finished", () => {
    const { r, sent } = reporter();
    r.report(A, 25);
    r.finish(A);
    expect(sent.map((p) => p.began_live)).toEqual([false, false]);
  });
});
