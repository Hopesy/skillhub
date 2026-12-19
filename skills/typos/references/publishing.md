# Publishing Markdown

Use `<skill>` for the Typos skill folder, `<copy>` for the prepared Markdown, and `<source-dir>` for the original article's directory. Keep the source intact unless the user requests edits.

## Article permissions

| Intent | Required permission | Example preset |
| --- | --- | --- |
| Save a private article for review | `posts:create` | AI 写作助手 |
| Publish a new public post | `posts:create` + `posts:publish` | 自动发布 |
| Replace an existing private post | `posts:update` | AI 写作助手 |
| Edit a public post or change visibility | `posts:update` + `posts:publish` | 内容同步 |
| Read existing metadata or Markdown | `posts:read` for public, `posts:read-private` for private | 内容同步 |

`own` limits private reads and changes to posts created with this key. Rotation preserves ownership. An existing key marked `isLegacy` on an upgraded site uses the scopes actually returned. A site returning 404/405 for `/me` is flagged `legacySite` and supports only the original POST workflow here. If an update is requested there, explain the same-slug overwrite and confirm the complete replacement, including explicit visibility, before using POST.

## Prepare and confirm

1. Read the article and the user's requested outcome. For a new post explicitly set `adminOnly: true` for private review, or `adminOnly: false` for public release. Clarify ambiguous visibility in the approval step. Keep a requested public release pending if the key lacks publish permission.
2. For an update, keep the target slug. Retrieve the current post via `GET /api/v1/posts/{slug}` if allowed and relevant. The server replaces the full body and metadata. Preserve title, description, category and cover from the article or current post. If key information is missing, ask for it before replacing content. To keep the current visibility and publication date on 1.3+, omit those two fields. Only change them at the user's request.
3. Fill missing metadata in the language of the article. Prefer a concise title from the first H1, an existing or evident date (today for a new post otherwise), a short semantic English kebab-case slug, a one-sentence abstract and 1–3 topical categories. Use an empty cover unless a hosted image or site path is available. Keep the original body below the YAML. Use simple top-level keys and quote YAML-sensitive text.

```markdown
---
title: "AI API 路径深度解析"
date: 2026-06-15
slug: ai-api-paths
description: "解析常见 AI API 接口后缀的设计与区别"
category: [技术, AI]
cover: ""
adminOnly: true
---

# 原文正文标题
```

4. Write the proposed version to a temporary copy. Use the file-specific preflight and image preview below. Add `--update` to both **post** commands for an existing post. The image script takes the original directory so relative references still resolve.

```bash
node "<skill>/scripts/upload.mjs" --check "<copy>"
node "<skill>/scripts/upload-images.mjs" "<copy>" --source-dir "<source-dir>" --dry-run
```

5. Show the proposed YAML, site, operation, visibility, slug and local image destinations for approval before external writes. Give the planned public URL only for a public release. A private article can still contain publicly hosted images. Flag that exposure and include image hosting in the approval. Honor existing approval covering the same content and actions. Keep private assets local if hosting them has not been authorized.

POST creates or replaces by slug. A preflight can detect visible collisions, but hidden articles may also use that slug. For strict create-only behavior use a token with create and no update permission. Resolve a known collision by choosing a fresh slug or confirming an update. Only PUT requires an existing post. A failed PUT must never be retried as a create automatically.

## Upload the approved version

If the preview lists local files, use the separate `imageHost` block in `config.json` with its own `baseUrl` and upload-scoped `token` or `authCode`. Optional fields include `uploadFolder`, `uploadChannel`, `channelName` and `expire`. The CloudFlare-ImgBed style helper sends a multipart `file` to `/upload` and rewrites Markdown images and HTML img sources in the copy. Verify any references in code samples or outside the article folder before uploading. Skip this step for hosted images.

```bash
node "<skill>/scripts/upload-images.mjs" "<copy>" --source-dir "<source-dir>"
```

Stop on missing images or a failed transfer. Some files may already be hosted after a partial failure. Reuse successful URLs when retrying. Review the rewritten copy and send **one** matching command.

```bash
# New post, POST /api/v1/posts
node "<skill>/scripts/upload.mjs" "<copy>"

# Existing post, PUT /api/v1/posts/{slug}
node "<skill>/scripts/upload.mjs" --update "<copy>"
```

The script sends raw Markdown and rechecks the key before writing. For structured JSON see [resources.md](resources.md).

Report the saved slug and visibility. Only `visibility: public` yields a public URL. For `private`, report a private post in the admin library. For `preserved` or `unknown`, report exactly that, or verify with an authorized detail request. A hidden article and a missing article may both return 404. Remove temporary copies when finished.

## Batch

Preflight all files and check for duplicate slugs. Present one table with metadata, intended action, visibility and image transfers for approval. Publish sequentially. Track completed, pending and failed items. Honor the rate limit and recovery guidance in [SKILL.md](../SKILL.md).
