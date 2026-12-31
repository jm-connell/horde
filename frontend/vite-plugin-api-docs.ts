import { copyFileSync, createReadStream, mkdirSync } from "node:fs";
import { createRequire } from "node:module";
import path from "node:path";
import type { Plugin } from "vite";

const FILES = [
  "init.js",
  "swagger-ui.css",
  "swagger-ui-bundle.js",
  "swagger-ui-bundle.js.LICENSE.txt",
];

/**
 * Puts Swagger UI into dist/docs/, for the API page the server has at /docs.
 * Copied, not bundled: it is no part of the app, and this way the service worker
 * (vite-plugin-sw.ts) does not make every phone download it.
 */
export function apiDocs(): Plugin {
  let root = process.cwd();
  const source = (name: string) =>
    name === "init.js"
      ? path.join(root, "api-docs/init.js")
      : createRequire(path.join(root, "package.json")).resolve(
          `swagger-ui-dist/${name}`
        );
  return {
    name: "horde-api-docs",
    configResolved(config) {
      root = config.root;
    },
    // In `vite dev` the page itself comes from the backend, through the proxy.
    configureServer(server) {
      server.middlewares.use("/docs", (req, res, next) => {
        const name = req.url?.slice(1) ?? "";
        if (!FILES.includes(name)) return next();
        const type = name.endsWith(".css") ? "css" : "javascript";
        res.setHeader("Content-Type", `text/${type}`);
        createReadStream(source(name)).pipe(res);
      });
    },
    writeBundle({ dir }) {
      const target = path.join(dir ?? "dist", "docs");
      mkdirSync(target, { recursive: true });
      for (const name of FILES)
        copyFileSync(source(name), path.join(target, name));
    },
  };
}
