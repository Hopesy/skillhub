# Typos API operations

Run `node scripts/typos.mjs METHOD resource[/id] [payload.json] [--apply]`. Paths are relative to `/api/v1/`. Quote paths containing query parameters. Use UTF-8 JSON files for bodies. GET returns `data`. Writes preview by default. Append `--apply` after authorization. Writes return a success result or a structured error. Keep the returned identifier.

## Operation map

| Resource | GET | POST | PUT | DELETE |
| --- | --- | --- | --- | --- |
| me | Current permissions | | | |
| posts | List or /{slug} | Create or replace by slug | /{slug} | /{slug} |
| daily | List or /{filename} | Create | /{filename} | /{filename} |
| moments | List or /{filename} | Create | /{filename} | /{filename} |
| comments | List or /{id} | /{id} to reply | | /{id} |
| home | Status, tools, books | | Section change | Section and ID in body |
| analytics | Totals and daily series | | | |

Lists return `items`, `limit` (default 20, maximum 100) and `offset` (default 0). Page only as far as needed. Use exact returned IDs. GET article details includes the source Markdown. Reading a private article needs `posts:read-private`. Comments cover public articles and omit contacts.

```bash
node scripts/typos.mjs GET "posts?limit=20&offset=0"
node scripts/typos.mjs GET posts/reading-notes
node scripts/typos.mjs GET "comments?slug=reading-notes"
node scripts/typos.mjs GET analytics
```

## Content

For articles prefer [the Markdown workflow](publishing.md). The JSON equivalent accepts `title`, `date`, `slug`, `description`, `category` (text or array), `cover`, `content` and `adminOnly`. Give new posts explicit visibility. POST with an existing slug can replace it. For updates use PUT with the current slug and full body. Include metadata that should survive replacement. Omit date and visibility to preserve them on Typos 1.3+. Publishing or changing a public article also requires `posts:publish`.

Daily notes and moments are public. A daily note needs `content`, a moment needs `imageUrl`. Supply hosted HTTP(S) or site-root-relative image URLs. Both accept `title`, `content`, `imageUrl` and a YYYY-MM-DD `date`. POST optionally accepts a unique `filename` such as `field-note.md`. Retain the returned ID including its extension. PUT replaces the item at that ID. Supply the full intended payload. Preview examples follow.

```bash
node scripts/typos.mjs POST daily note.json
node scripts/typos.mjs POST moments photo.json
node scripts/typos.mjs PUT daily/field-note.md note.json
node scripts/typos.mjs DELETE moments/photo.md
```

## Comments and home

Use `POST comments/{id}` with `{"content":"感谢阅读"}` for an administrator reply of up to 500 characters. Delete by the precise comment ID. Confirm the intended thread before a cascading delete.

Read `GET home` before editing. Preserve unchanged fields and IDs on existing tools and books. For a new entry omit the ID. Read the section again after writing to obtain a generated ID. `home:update` covers all changes including removal.

| Command | Example body |
| --- | --- |
| PUT home | `{"section":"status","data":{"text":"READING","location":"GUANG ZHOU"}}` |
| PUT home | `{"section":"tool","data":{"name":"Docs","link":"https://example.com/","visible":true}}` |
| PUT home | `{"section":"book","data":{"title":"A book","author":"Author","status":"reading","visible":true}}` |
| PUT home | `{"section":"reorder","target":"book","ids":["first-id","second-id"]}` |
| DELETE home | `{"section":"book","id":"book-id"}` |

## Analytics

`GET analytics` requires `analytics:read`. The `total` field is cumulative page views since counting began. The 30 items in `views` and `browsers` run from oldest to today in UTC+8. For the last seven days use the final seven entries and label the partial current day. Daily browser counts are estimates. A returning browser can contribute once on each day, so report daily estimates separately from unique visitors over the full period.
