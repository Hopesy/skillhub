#!/usr/bin/env node
import { connect, fail, run, readBody } from "./client.mjs";
import { savePost } from "./posts.mjs";

// Inspect only the simple top-level fields used in the skill's confirmation step.
function metadata(markdown) {
  const block = /^---[ \t]*\r?\n([\s\S]*?)^---[ \t]*\r?$/m;
  const match = markdown.match(block);
  if (!match || match.index !== 0) return {};
  const fields = {};
  for (const line of match[1].split(/\r?\n/)) {
    const pair = /^(slug|adminOnly|admin_only)\s*:\s*(.*)$/.exec(line);
    if (!pair) continue;
    const key = pair[1] === "slug" ? "slug" : "adminOnly";
    const value = pair[2].replace(/\s+#.*$/, "").trim().replace(/^(['"])(.*)\1$/, "$2");
    if (key in fields) fail("Duplicate " + key + " in frontmatter.");
    if (key === "slug") {
      fields.slug = value;
    } else {
      if (!/^(true|false)$/i.test(value)) fail("Use adminOnly: true or adminOnly: false.");
      fields.adminOnly = value.toLowerCase() === "true";
    }
  }
  return fields;
}

await run(async () => {
  const args = process.argv.slice(2);
  const check = args.includes("--check");
  const update = args.includes("--update");
  const files = args.filter(arg => !["--check", "--update"].includes(arg));
  if (files.length > 1 || files[0]?.startsWith("-") || (!files.length && (!check || update))) {
    fail("Usage: node upload.mjs [--check] [--update] <article.md> | --check");
  }

  const client = await connect();
  if (!files.length) return { ok: true, baseUrl: client.baseUrl, ...await client.identity() };
  const body = await readBody(files[0]);
  return savePost(client, { ...metadata(body), body, type: "text/markdown", update, check });
});
