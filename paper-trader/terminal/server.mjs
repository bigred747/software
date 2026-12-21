import { createServer } from "node:http";
import { readFile } from "node:fs/promises";
import { extname, join, normalize } from "node:path";
import { fileURLToPath } from "node:url";
import { handleApi } from "./server/market.mjs";

const root = fileURLToPath(new URL("./dist", import.meta.url));
const types = {
  ".html": "text/html; charset=utf-8",
  ".js": "text/javascript; charset=utf-8",
  ".css": "text/css; charset=utf-8",
  ".svg": "image/svg+xml",
  ".json": "application/json",
};

const server = createServer(async (req, res) => {
  if (req.url?.startsWith("/api/")) {
    const handled = await handleApi(req, res);
    if (!handled) {
      res.statusCode = 404;
      res.end("Not found");
    }
    return;
  }
  const path = normalize(decodeURIComponent((req.url || "/").split("?")[0]));
  const file = path === "/" ? "/index.html" : path;
  const full = join(root, file);
  if (!full.startsWith(root)) {
    res.statusCode = 403;
    res.end("Forbidden");
    return;
  }
  try {
    const body = await readFile(full);
    res.setHeader("Content-Type", types[extname(full)] || "application/octet-stream");
    res.end(body);
  } catch {
    const body = await readFile(join(root, "index.html"));
    res.setHeader("Content-Type", "text/html; charset=utf-8");
    res.end(body);
  }
});

const port = Number(process.env.PORT || 8794);
server.listen(port, "127.0.0.1", () => {
  console.log(`Options terminal http://127.0.0.1:${port}/`);
});
