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

function reporter() {
  const sent: StreamWatchWrite[] = [];
  let now = 0;
  const r = new StreamWatchReporter(
    (p) => sent.push(p),
    () => now
  );
  return { r, sent, tick: (ms: number) => (now += ms) };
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

  it("notes a live broadcast once it has played a while", () => {
    const { r, sent, tick } = reporter();
    const live = { ...B, live: true };
    // Where it is in the live timeline says nothing about how long it played.
    r.report(live, 5400);
    for (let i = 0; i < 19; i++) {
      tick(1000);
      r.report(live, 5401 + i);
    }
    expect(sent).toEqual([]);
    tick(1000);
    r.report(live, 5420);
    expect(sent).toEqual([
      expect.objectContaining({
        url: B.url,
        live: true,
        position_sec: 0,
        finished: false,
      }),
    ]);
    // Again while it plays, no more often than a stream's position: a report
    // that did not arrive is made up for.
    for (let i = 1; i <= 30; i++) {
      tick(1000);
      r.report(live, 5420 + i);
      expect(sent).toHaveLength(i < 30 ? 1 : 2);
    }
    r.flush();
    r.finish(live);
    expect(sent).toHaveLength(2);
  });

  it("reports a stream at once after a live broadcast", () => {
    const { r, sent, tick } = reporter();
    const live = { ...B, live: true };
    r.report(live, 100);
    for (let i = 1; i <= 20; i++) {
      tick(1000);
      r.report(live, 100 + i);
    }
    expect(sent).toHaveLength(1);
    tick(1000);
    r.report(A, 20);
    expect(sent.map((p) => [p.url, p.live])).toEqual([
      [B.url, true],
      [A.url, false],
    ]);
  });

  it("does not count the time a live broadcast was paused or left", () => {
    const { r, sent, tick } = reporter();
    const live = { ...B, live: true };
    r.report(live, 100);
    tick(2000);
    r.report(live, 102);
    // Paused for a minute, then a look at another video.
    tick(60_000);
    r.report(live, 103);
    r.report(A, 5);
    tick(60_000);
    r.report(live, 300);
    tick(2000);
    r.report(live, 302);
    expect(sent).toEqual([]);
  });

  it("sends a stream's last position when a live broadcast starts", () => {
    const { r, sent } = reporter();
    r.report(A, 25);
    r.report(A, 40);
    r.report({ ...B, live: true }, 100);
    expect(sent.map((p) => [p.url, p.position_sec])).toEqual([
      [A.url, 25],
      [A.url, 40],
    ]);
  });

  it("records the end as finished, but not the end of a live broadcast", () => {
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
});
