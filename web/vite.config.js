import { createReadStream, existsSync, readdirSync, statSync } from "node:fs";
import { join, resolve } from "node:path";
import { createGzip } from "node:zlib";
import { defineConfig } from "vite";

const ROOT = resolve(import.meta.dirname, "..");
const TIMELINES = join(ROOT, "data", "timelines");
const MINIMAPS = join(ROOT, "assets", "web", "minimap");

const TYPES = { ".json": "application/json", ".png": "image/png", ".webp": "image/webp" };

function sendFile(req, res, path) {
  if (!existsSync(path) || !statSync(path).isFile()) {
    res.statusCode = 404;
    return res.end("not found");
  }
  const ext = path.slice(path.lastIndexOf("."));
  res.setHeader("Content-Type", TYPES[ext] ?? "application/octet-stream");
  res.setHeader("Cache-Control", "no-cache");
  if (ext === ".json" && /\bgzip\b/.test(req.headers["accept-encoding"] ?? "")) {
    res.setHeader("Content-Encoding", "gzip");
    return createReadStream(path).pipe(createGzip({ level: 6 })).pipe(res);
  }
  createReadStream(path).pipe(res);
}

function sendJson(res, value) {
  res.setHeader("Content-Type", "application/json");
  res.end(JSON.stringify(value));
}

const list = (dir, re) => (existsSync(dir) ? readdirSync(dir).filter((n) => re.test(n)) : []);

/** Serves local replay data (data/, assets/ are gitignored and live outside web/). */
function localData() {
  return {
    name: "local-data",
    configureServer(server) {
      server.middlewares.use((req, res, next) => {
        const url = new URL(req.url, "http://x");
        const p = url.pathname;
        let m;
        if (p === "/api/timelines") {
          return sendJson(res, list(TIMELINES, /^\d+\.json$/).map((n) => Number(n.slice(0, -5))).sort((a, b) => b - a));
        }
        if (p === "/api/minimaps") {
          return sendJson(res, list(MINIMAPS, /^\d+$/).map(Number).sort((a, b) => a - b));
        }
        if ((m = p.match(/^\/timelines\/(\d+)\.json$/))) {
          return sendFile(req, res, join(TIMELINES, `${m[1]}.json`));
        }
        if ((m = p.match(/^\/minimap\/(\d+)\/([a-z_]+\.(?:json|png|webp))$/))) {
          return sendFile(req, res, join(MINIMAPS, m[1], m[2]));
        }
        next();
      });
    },
  };
}

export default defineConfig({
  plugins: [localData()],
});
