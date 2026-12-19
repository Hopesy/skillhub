import { requireGrant, fail } from "./client.mjs";

export async function savePost(client, { body, slug, adminOnly, update, check, type }) {
  if (update && !slug) fail("An update requires the target slug.");
  if (slug !== undefined && !/^[a-z0-9_-]{1,200}$/.test(slug)) fail("Use a stable lowercase ASCII slug.");
  if (adminOnly !== undefined && typeof adminOnly !== "boolean") fail("Use a boolean adminOnly.");
  const { baseUrl, request } = client;
  const me = await client.identity();
  if (update && me.legacySite) fail("Update-only PUT requires Typos 1.3.0 or later.", me);
  if (!me.legacySite) {
    requireGrant(me, update ? "posts:update" : "posts:create");
    if (adminOnly === false) requireGrant(me, "posts:publish");
  }
  const has = scope => me.scopes?.includes("posts:" + scope);
  const visibility = adminOnly === true ? "private" : adminOnly === false ? "public"
    : update ? "preserved" : !me.legacySite && !has("publish") ? "private" : "unknown";
  const method = update ? "PUT" : "POST";
  if (check) {
    let existing = "unchecked";
    if (slug && (has("read") || has("read-private"))) {
      const post = await request("posts/" + slug, { allowMissing: true });
      existing = !post ? "notFoundOrHidden" : post.adminOnly ? "private" : "public";
      if (post && !update) fail("POST_ALREADY_EXISTS", { slug, existing, preflight: true });
      if (post && !post.adminOnly) requireGrant(me, "posts:publish");
      if (!post && update && has("read") && has("read-private")) fail("POST_NOT_VISIBLE", { slug, preflight: true });
    }
    return { ok: true, check: true, baseUrl, ...me, slug, existing, visibility, method };
  }
  const saved = await request(update ? "posts/" + slug : "posts", { method, body, type });
  if (typeof saved.slug !== "string" || !saved.slug || (slug && saved.slug !== slug)) {
    fail("Unexpected save result. Check the site before retrying.", { outcomeUnknown: true });
  }
  return { ok: true, slug: saved.slug, visibility, url: visibility === "public"
    ? baseUrl + "/posts/" + encodeURIComponent(saved.slug) : null, ...(me.legacySite && { legacySite: true }) };
}
