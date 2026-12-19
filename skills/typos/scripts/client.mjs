import { readFile } from "node:fs/promises";
import { homedir } from "node:os";
import { join } from "node:path";
import { setTimeout as delay } from "node:timers/promises";

class CommandError extends Error {
  constructor(error, details) {
    super(error);
    this.result = { ok: false, error, ...details };
  }
}

export function fail(error, extra = {}) {
  throw new CommandError(error, extra);
}

// Let Node flush stdout and finish pending network callbacks before exiting.
export async function run(command) {
  try {
    const result = await command();
    if (result) console.log(JSON.stringify(result));
  } catch (error) {
    const result = error instanceof CommandError ? error.result : { ok: false, error: "Command failed. Check the input and local files." };
    console.log(JSON.stringify(result));
    process.exitCode = 1;
  }
}

export async function readConfig() {
  const local = new URL("../config.json", import.meta.url);
  const shared = join(homedir(), ".config", "typos", "config.json");
  for (const file of [local, shared]) {
    try {
      return JSON.parse((await readFile(file, "utf8")).replace(/^\uFEFF/, ""));
    } catch (error) {
      if (error.code !== "ENOENT") fail("Check config.json syntax and file permissions.");
    }
  }
  fail("Configure ~/.config/typos/config.json or a skill-local config.json.");
}

export async function connect() {
  const { TYPOS_URL, TYPOS_TOKEN } = process.env;
  const { baseUrl, token } = TYPOS_URL || TYPOS_TOKEN
    ? { baseUrl: TYPOS_URL, token: TYPOS_TOKEN }
    : await readConfig();
  if (!baseUrl || !token) fail("Supply the site URL and token together in one source.");
  let url;
  try { url = new URL(baseUrl); } catch { fail("Invalid Typos baseUrl."); }
  const local = ["localhost", "127.0.0.1", "[::1]"].includes(url.hostname);
  if ((url.protocol !== "https:" && !(local && url.protocol === "http:")) ||
      url.username || url.password || url.search || url.hash) {
    fail("Use the HTTPS site root or a local test server.");
  }
  const root = url.href.replace(/\/+$/, "");

  async function request(path, options = {}, retried = false) {
    const { method = "GET", body, type = "application/json", allowMissing = false } = options;
    const write = method !== "GET";
    try {
      const response = await fetch(root + "/api/v1/" + path, {
        method, redirect: "error", signal: AbortSignal.timeout(30000),
        headers: { Authorization: "Bearer " + token, ...(body && { "Content-Type": type }) },
        body,
      });
      const { status } = response;
      if (allowMissing && (status === 404 || (path === "me" && status === 405))) return null;
      const data = await response.json().catch(() => null);
      if (!response.ok) {
        const error = /^[A-Z][A-Z_]{1,64}$/.test(data?.error) ? data.error : "HTTP " + status;
        if (status === 429) {
          const retryAfter = response.headers.get("retry-after");
          const seconds = Number(retryAfter);
          // Retry only the rejected step. Checking /me again can consume the next slot.
          if (error === "RATE_LIMITED" && !retried && Number.isInteger(seconds) && seconds >= 1 && seconds <= 60) {
            await delay(seconds * 1000);
            return request(path, options, true);
          }
          fail(error, { status, retryAfter, retried });
        }
        fail(error, { status, outcomeUnknown: write && status >= 500 });
      }
      if (!data || typeof data !== "object" || (write && data.success !== true)) {
        fail("Unexpected API response.", { outcomeUnknown: write });
      }
      return data;
    } catch (error) {
      if (error instanceof CommandError) throw error;
      if (!write && !retried && ["ECONNRESET", "UND_ERR_SOCKET"].includes(error.cause?.code)) {
        await delay(500);
        return request(path, options, true);
      }
      fail("Typos request failed. Check the site URL and connection.", { outcomeUnknown: write });
    }
  }

  async function identity() {
    const me = await request("me", { allowMissing: true });
    if (!me) return { legacySite: true };
    const { scopes, postRange, expiresAt, rateLimit, isLegacy } = me;
    if (!Array.isArray(scopes) || !["all", "own"].includes(postRange)) fail("Invalid /me response.");
    return { scopes, postRange, expiresAt, rateLimit, isLegacy };
  }
  return { baseUrl: root, request, identity };
}

export function requireGrant(me, required) {
  if (!me.scopes?.includes(required)) fail("SCOPE_REQUIRED", { required, preflight: true });
}

export async function readBody(file) {
  let raw;
  try { raw = (await readFile(file, "utf8")).replace(/^\uFEFF/, ""); }
  catch { fail("Cannot read input file."); }
  if (!raw.trim()) fail("Empty input file.");
  if (Buffer.byteLength(raw) > 1024 * 1024) fail("BODY_TOO_LARGE", { status: 413 });
  return raw;
}
