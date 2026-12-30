import http from "node:http";
import type { AddressInfo } from "node:net";

/** Where a proxy sends what it is asked for. */
export interface Route {
  /** Horde's own address. */
  target: string;
  /** The path of the proxy's address that is Horde's ("" for all of it). */
  base: string;
  /** Take the path off on the way (nginx's `proxy_pass http://horde/;`), or pass
   *  it on (`proxy_pass http://horde;`). */
  strip?: boolean;
  /** Paths outside `base` that go to Horde too. */
  also?: string[];
}

/** A reverse proxy that gives Horde one path of its address. */
export interface PathProxy {
  /** `http://127.0.0.1:<port>`, shared with whatever else the host serves. */
  origin: string;
  /** Requests for paths that are not Horde's: another app would get them. */
  strays: string[];
  /** Answers of 400 and up, with what was asked. */
  refused: string[];
  /** Change the proxy's settings, at the same address. */
  route: (next: Route) => void;
  close: () => Promise<void>;
}

export async function startProxy(first: Route): Promise<PathProxy> {
  let route = first;
  const strays: string[] = [];
  const refused: string[] = [];
  const server = http.createServer((req, res) => {
    const url = req.url ?? "/";
    const { base, strip, also = [] } = route;
    const under =
      url.startsWith(base) && /^([/?]|$)/.test(url.slice(base.length));
    if (!under && !also.includes(url)) {
      strays.push(`${req.method} ${url}`);
      res.writeHead(url === "/" ? 200 : 404, { "Content-Type": "text/html" });
      res.end("<title>Another app</title>Another app");
      return;
    }
    const path = strip && under ? url.slice(base.length) : url;
    const to = new URL(route.target);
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
    route: (next) => (route = next),
    close: () =>
      new Promise((done) => {
        server.closeAllConnections();
        server.close(() => done());
      }),
  };
}
