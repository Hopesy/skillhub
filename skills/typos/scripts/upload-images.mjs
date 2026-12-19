#!/usr/bin/env node
/**
 * Upload local images referenced by a Markdown file to a self-hosted
 * CloudFlare-ImgBed image host (e.g. https://images.example.com),
 * then rewrite the references in place to the hosted URLs.
 *
 * Usage:
 *   node upload-images.mjs <markdown-file> [--source-dir <original-directory>] [--dry-run]
 *
 * Uses the local or shared config.json imageHost section:
 *   {
 *     "imageHost": {
 *       "baseUrl": "https://images.example.com",
 *       "token": "API Token with upload permission",   // or use "authCode"
 *       "uploadFolder": "typos",                       // optional
 *       "uploadChannel": "telegram",                   // optional
 *       "channelName": "...",                          // optional
 *       "returnFormat": "full",                        // default full
 *       "expire": "forever"                            // optional
 *     }
 *   }
 *
 * Prints JSON to stdout:
 *   { "ok": true, "uploaded": [{ "from": "...", "to": "https://..." }], "skipped": ["..."] }
 *   { "ok": false, "error": "...", "failed": [...] }
 */

import { readFile, writeFile, stat } from "node:fs/promises";
import { dirname, resolve } from "node:path";
import { fail, readConfig, run } from "./client.mjs";

async function loadConfig() {
  const config = await readConfig();
  if (!config.imageHost || !config.imageHost.baseUrl) {
    fail(
      "config.json has no imageHost.baseUrl. Add an imageHost block (see config.example.json) so local images can be uploaded before publishing.",
    );
  }
  const host = config.imageHost;
  if (!host.token && !host.authCode) {
    fail("imageHost needs a token (API Token with upload permission) or an authCode.");
  }
  return config;
}

const MD_IMAGE_RE = /!\[[^\]]*\]\(\s*(<[^>]+>|[^\s)]+)(?:\s+(?:"[^"]*"|'[^']*'|\([^)]*\)))?\s*\)/g;
const HTML_IMAGE_RE = /(<img\b[^>]*?\bsrc\s*=\s*["'])([^"']+)(["'][^>]*>)/gi;

function isRemote(ref) {
  return /^(https?:)?\/\//i.test(ref) || /^data:/i.test(ref) || /^blob:/i.test(ref);
}

function cleanRef(raw) {
  let ref = raw.trim();
  if (ref.startsWith("<") && ref.endsWith(">")) ref = ref.slice(1, -1).trim();
  // strip ?query and #fragment for the filesystem lookup, keep them out of upload
  const cut = ref.search(/[?#]/);
  if (cut >= 0) ref = ref.slice(0, cut);
  try {
    ref = decodeURIComponent(ref);
  } catch {
    /* keep as-is */
  }
  return ref;
}

/** Collect candidate image references from the markdown text. */
function collectRefs(markdown) {
  const refs = [];
  for (const m of markdown.matchAll(MD_IMAGE_RE)) {
    refs.push(m[1]);
  }
  for (const m of markdown.matchAll(HTML_IMAGE_RE)) {
    refs.push(m[2]);
  }
  return [...new Set(refs.map((r) => r.trim()))];
}

/** Resolve a reference against the markdown file's directory. Returns null if not a local file. */
async function resolveLocal(ref, mdDir) {
  if (isRemote(ref) || ref.startsWith("#")) return null;
  const cleaned = cleanRef(ref);
  if (!cleaned) return null;

  if (cleaned.startsWith("/") || isRemote(cleaned)) return null;
  const path = resolve(mdDir, cleaned);
  const info = await stat(path).catch(() => null);
  if (!info?.isFile()) fail("Missing local image.", { ref });
  return path;
}

function buildUploadUrl(host) {
  const base = host.baseUrl.replace(/\/+$/, "");
  const url = new URL(`${base}/upload`);
  url.searchParams.set("returnFormat", host.returnFormat || "full");
  url.searchParams.set("responseFormat", "array");
  if (host.uploadFolder) url.searchParams.set("uploadFolder", host.uploadFolder);
  if (host.uploadChannel) url.searchParams.set("uploadChannel", host.uploadChannel);
  if (host.channelName) url.searchParams.set("channelName", host.channelName);
  if (host.expire) url.searchParams.set("expire", host.expire);
  if (!host.token && host.authCode) url.searchParams.set("authCode", host.authCode);
  return url.toString();
}

async function uploadOne(filePath, host, uploadUrl) {
  const data = await readFile(filePath);
  const form = new FormData();
  form.append("file", new Blob([data]), filePath.split(/[\\/]/).pop() || "image");

  const headers = {};
  if (host.token) headers.Authorization = `Bearer ${host.token}`;

  let response;
  try {
    response = await fetch(uploadUrl, { method: "POST", headers, body: form, redirect: "error" });
  } catch (error) {
    throw new Error(`network error: ${error.message}`);
  }

  const text = await response.text();
  let body;
  try {
    body = JSON.parse(text);
  } catch {
    body = { raw: text };
  }

  if (!response.ok) {
    throw new Error(`Image host returned HTTP ${response.status}`);
  }

  const item = Array.isArray(body) ? body[0] : body;
  if (!item) throw new Error("empty upload response");
  const src = typeof item.src === "string" ? item.src : "";
  const base = host.baseUrl.replace(/\/+$/, "");
  let url = "";
  if (/^https?:\/\//i.test(src)) url = src;
  else if (item.publicUrl) url = item.publicUrl;
  else if (src) url = `${base}${src.startsWith("/") ? "" : "/"}${src}`;
  else if (typeof item.url === "string") url = item.url;
  if (!url) throw new Error("No URL in image upload response.");
  return url;
}

function escapeRegExp(s) {
  return s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

/** Replace every occurrence of a reference with the hosted url. */
function replaceRef(markdown, ref, url) {
  let out = markdown;
  // markdown images: ![alt](ref) / ![alt](<ref>) / with optional title
  const mdRe = new RegExp(
    `(!\\[[^\\]]*\\]\\(\\s*)(<[^>]*${escapeRegExp(ref)}[^>]*>|${escapeRegExp(ref)})(\\s*(?:"[^"]*"|'[^']*'|\\([^)]*\\))?\\s*\\))`,
    "g",
  );
  out = out.replace(mdRe, (_, a, _b, c) => `${a}${url}${c}`);
  // html <img src="ref">
  const htmlRe = new RegExp(`(<img\\b[^>]*?\\bsrc\\s*=\\s*["'])(${escapeRegExp(ref)})(["'])`, "gi");
  out = out.replace(htmlRe, (_, a, _b, c) => `${a}${url}${c}`);
  return out;
}

async function main() {
  const dryRun = process.argv.includes("--dry-run");
  const args = process.argv.slice(2).filter(a => a !== "--dry-run");
  const [fileArg, option, sourceDir] = args;
  if (!fileArg || (args.length !== 1 && !(args.length === 3 && option === "--source-dir" && sourceDir))) {
    fail("Usage: node upload-images.mjs <markdown-file> [--source-dir <original-directory>] [--dry-run]");
  }

  const mdPath = resolve(process.cwd(), fileArg);
  let markdown;
  try {
    markdown = await readFile(mdPath, "utf8");
  } catch (error) {
    fail(`Cannot read markdown file: ${error.message}`);
  }

  const refs = collectRefs(markdown);
  const mdDir = sourceDir ? resolve(sourceDir) : dirname(mdPath);

  const locals = [];
  const skipped = [];
  for (const ref of refs) {
    if (isRemote(ref)) {
      skipped.push(ref);
      continue;
    }
    const local = await resolveLocal(ref, mdDir);
    if (local) locals.push({ ref, path: local });
    else skipped.push(ref);
  }

  // De-duplicate by resolved path; keep every spelling of the reference
  // (e.g. "./pic%20one.jpg" in markdown and "./pic one.jpg" in <img>).
  const byPath = new Map();
  for (const l of locals) {
    if (!byPath.has(l.path)) byPath.set(l.path, []);
    if (!byPath.get(l.path).includes(l.ref)) byPath.get(l.path).push(l.ref);
  }
  const unique = [...byPath.entries()].map(([path, refs]) => ({ path, refs }));

  if (unique.length === 0) {
    console.log(JSON.stringify({ ok: true, uploaded: [], skipped }));
    return;
  }

  if (dryRun) {
    console.log(
      JSON.stringify({
        ok: true,
        dryRun: true,
        local: unique.map((u) => ({ refs: u.refs, path: u.path })),
        skipped,
      }),
    );
    return;
  }

  const config = await loadConfig();
  const host = config.imageHost;
  const uploadUrl = buildUploadUrl(host);

  const uploaded = [];
  const failed = [];
  let out = markdown;

  for (const item of unique) {
    try {
      const url = await uploadOne(item.path, host, uploadUrl);
      for (const ref of item.refs) {
        uploaded.push({ from: ref, to: url });
        out = replaceRef(out, ref, url);
      }
    } catch (error) {
      failed.push({ refs: item.refs, path: item.path, error: error.message });
    }
  }

  if (failed.length > 0) {
    // Do not write anything: a broken image link is worse than a retry.
    fail(`image upload failed for ${failed.length} file(s)`, { uploaded, failed });
  }

  await writeFile(mdPath, out, "utf8");
  console.log(JSON.stringify({ ok: true, uploaded, skipped }));
}

await run(main);
