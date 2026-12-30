import { afterEach, expect, it, vi } from "vitest";
import { api } from "./api";

afterEach(() => vi.unstubAllGlobals());

// Without the header the server takes the body for text and answers 422.
it("sends every change of an Ask channel as JSON", async () => {
  const fetched = vi.fn<typeof fetch>(async () => Response.json({}));
  vi.stubGlobal("fetch", fetched);

  await api.addAskChannel("https://www.youtube.com/@kiln", false);
  await api.setAskChannelStreams(1, true);
  await api.setAskChannelLimit(1, 200);

  const types = fetched.mock.calls.map(([, init]) =>
    new Headers(init?.headers).get("Content-Type")
  );
  expect(types).toEqual(Array(3).fill("application/json"));
});
