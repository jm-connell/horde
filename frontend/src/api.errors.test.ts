import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError, api, PROXY_TOO_LARGE } from "./api";

function respondWith(status: number, body: unknown) {
  vi.stubGlobal(
    "fetch",
    vi.fn().mockResolvedValue(
      new Response(JSON.stringify(body), {
        status,
        headers: { "Content-Type": "application/json" },
      })
    )
  );
}

async function failure(): Promise<ApiError> {
  try {
    await api.getVideo(1);
  } catch (err) {
    if (err instanceof ApiError) return err;
    throw err;
  }
  throw new Error("expected the request to fail");
}

afterEach(() => vi.unstubAllGlobals());

describe("ApiError", () => {
  it("reads detail, code and extra from the error envelope", async () => {
    respondWith(409, {
      detail: "Already in library",
      code: "already_in_library",
      extra: { error_kind: "unknown" },
    });
    const err = await failure();
    expect(err.message).toBe("Already in library");
    expect(err.code).toBe("already_in_library");
    expect(err.status).toBe(409);
    expect(err.errorKind).toBe("unknown");
  });

  it("falls back to the status text for a body that is not JSON", async () => {
    vi.stubGlobal(
      "fetch",
      vi
        .fn()
        .mockResolvedValue(
          new Response("<html>", { status: 502, statusText: "Bad Gateway" })
        )
    );
    const err = await failure();
    expect(err.message).toBe("Bad Gateway");
    expect(err.status).toBe(502);
  });

  it("tells the proxy's 413 from Horde's own", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response("<html>413 Request Entity Too Large</html>", {
          status: 413,
          statusText: "Request Entity Too Large",
        })
      )
    );
    const byProxy = await failure();
    expect(byProxy.message).toContain("The web server in front of Horde");
    expect(byProxy.code).toBe(PROXY_TOO_LARGE);

    respondWith(413, {
      detail: "File too large (max 8 MB)",
      code: "payload_too_large",
    });
    const own = await failure();
    expect(own.message).toBe("File too large (max 8 MB)");
    expect(own.code).toBe("payload_too_large");
  });
});
