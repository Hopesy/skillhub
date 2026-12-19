#!/usr/bin/env node
// JSON operations on the Typos v1 resources. Omit --apply to preview a write.
import { connect, fail, run, readBody, requireGrant } from "./client.mjs";
import { savePost } from "./posts.mjs";

const usage = "Usage: node typos.mjs METHOD resource[/id][?query] [body.json] [--apply]";
await run(async () => {
  const args = process.argv.slice(2);
  const apply = args.at(-1) === "--apply";
  if (apply) args.pop();
  const [method, path, file] = args;
  if (!path || args.length > 3 || !["GET", "POST", "PUT", "DELETE"].includes(method)) fail(usage);

  const match = /^([a-z]+)(?:\/([^/?#\\]+))?(?:\?([^#]+))?$/.exec(path);
  if (!match) fail("Pass a relative v1 resource, e.g. daily or posts/my-slug.");
  const [, resource, id, query] = match;
  const read = method === "GET";
  const content = ["posts", "daily", "moments"].includes(resource);
  const home = resource === "home";
  const comment = resource === "comments";
  if (id === "." || id === ".." || (query && (!read || id || !(content || comment)))) fail(usage);
  const needsBody = !read && (method !== "DELETE" || home);
  if (Boolean(file) !== needsBody || (read && apply)) fail(usage);

  function action() {
    if (read) {
      if (content || comment || (!id && ["me", "analytics", "home"].includes(resource))) return "read";
    } else if (content) {
      if (method === "POST" && !id) return "create";
      if (method === "PUT" && id) return "update";
      if (method === "DELETE" && id) return "delete";
    } else if (comment && id) {
      if (method === "POST") return "reply";
      if (method === "DELETE") return "delete";
    } else if (home && !id && ["PUT", "DELETE"].includes(method)) return "update";
    fail("Unsupported Typos operation.", { method, path });
  }
  const scope = resource + ":" + action();
  const client = await connect();
  if (read) {
    const data = resource === "me" ? await client.identity() : await client.request(path);
    return { ok: true, baseUrl: client.baseUrl, data };
  }

  const body = file ? await readBody(file) : undefined;
  let payload;
  if (body) {
    try { payload = JSON.parse(body); } catch { fail("Expected valid JSON input."); }
    if (!payload || typeof payload !== "object" || Array.isArray(payload)) fail("Expected a JSON object.");
  }
  if (resource === "posts" && payload) {
    if (id && payload.slug !== undefined && payload.slug !== id) fail("The body slug differs from the target.");
    if (typeof payload.content !== "string" || !payload.content.trim()) fail("Post content is required.");
    if ("adminOnly" in payload && "admin_only" in payload) fail("Duplicate visibility field.");
    return savePost(client, {
      body, slug: id ?? payload.slug, adminOnly: "adminOnly" in payload ? payload.adminOnly : payload.admin_only,
      update: method === "PUT", check: !apply,
    });
  }
  const me = await client.identity();
  if (me.legacySite) fail("This operation requires Typos 1.3.0 or later.");
  requireGrant(me, scope);
  if (!apply) {
    return { ok: true, check: true, baseUrl: client.baseUrl, method, path, required: scope,
      postRange: resource === "posts" ? me.postRange : undefined, section: payload?.section,
      id: payload?.id ?? payload?.filename };
  }
  return { ok: true, data: await client.request(path, { method, body }) };
});
