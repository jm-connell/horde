import http from "node:http";
import type { AddressInfo } from "node:net";

/** A reverse proxy that gives Horde one path of its address. */
export interface PathProxy {
  /** `http://127.0.0.1:<port>`, shared with whatever else the host serves. */
  origin: string;
  /** Requests for paths that are not Horde's: another app would get them. */
  strays: string[];
  /** Answers of 400 and up, with what was asked. */
  refused: string[];
  close: () => Promise<void>;
}

/**
 * Serve `base` of a new address from Horde at `target`, as nginx does.
 * `strip`: take the path off on the way (`proxy_pass http://horde/;`), else pass
 * it on (`proxy_pass http://horde;`). Everything else is a 404 of its own.
 */
export async function startProxy(
  target: string,
  base: string,
  { strip }: { strip: boolean }
): Promise<PathProxy> {
  const to = new URL(target);
  const strays: string[] = [];
  const refused: string[] = [];
  const server = http.createServer((req, res) => {
    const url = req.url ?? "/";
    if (
      (url !== base && !/^[/?]/.test(url.slice(base.length))) ||
      !url.startsWith(base)
    ) {
      strays.push(`${req.method} ${url}`);
      res.writeHead(404, { "Content-Type": "text/plain" });
      res.end("Not Horde's");
      return;
    }
    const path = strip ? url.slice(base.length) || "/" : url;
    const forwarded = http.request(
      {
        host: to.hostname,
        port: to.port,
        method: req.method,
        path: path.startsWith("/") ? path : `/${path}`,
        headers: req.headers,
      },
      (answer) => {
        const status = answer.statusCode ?? 502;
        if (status >= 400) refused.push(`${status} ${req.method} ${url}`);
        res.writeHead(status, answer.headers);
        answer.pipe(res);
      }
    );
    // The browser leaves event streams and videos half read.
    res.on("close", () => forwarded.destroy());
    forwarded.on("error", () => res.destroy());
    req.pipe(forwarded);
  });
  await new Promise<void>((done) => server.listen(0, "127.0.0.1", done));
  const { port } = server.address() as AddressInfo;
  return {
    origin: `http://127.0.0.1:${port}`,
    strays,
    refused,
    close: () =>
      new Promise((done) => {
        server.closeAllConnections();
        server.close(() => done());
      }),
  };
}
