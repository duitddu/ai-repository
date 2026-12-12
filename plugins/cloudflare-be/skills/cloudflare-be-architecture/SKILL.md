---
name: cloudflare-be-architecture
description: >-
  Production architecture, cold-start optimization, and performance guide for
  Cloudflare Workers + D1 (SQLite) + R2 + Hono backends. Activate this skill
  whenever designing, building, migrating, reviewing, or optimizing a Cloudflare
  Workers backend, D1 database queries/pagination/indexes, R2 presigned URLs, or
  serverless cold-start latency.
metadata:
  author: a20
  last-updated: '2026-12-12'
  keywords:
  - cloudflare
  - workers
  - d1
  - r2
  - hono
  - cold-start
  - presigned-url
  - cursor-pagination
  - backend-architecture
---

# Cloudflare Backend Architecture (Workers + D1 + R2 + Hono)

Follow these architectural standards and patterns whenever building, reviewing, or optimizing a backend on Cloudflare Workers, D1, and R2.

---

## 1. Bundle Size & V8 Isolate Cold-Start Optimization (< 250 KB Rule)

Cloudflare Workers run on V8 isolates that parse and compile the bundled JavaScript on cold start. Bundle size directly determines cold-start latency.

### Rules
1. **Never install or bundle `@aws-sdk/client-s3` or `@aws-sdk/s3-request-presigner`** in a Cloudflare Worker. They pull in `@smithy/*` and XML parsers that add **~600 KB+** to the bundle.
2. **Server-side R2 operations**: Always use the native Cloudflare R2 binding (`env.MEDIA_BUCKET.put()`, `env.MEDIA_BUCKET.delete()`, `env.MEDIA_BUCKET.get()`) for zero HTTP hop and zero SDK overhead.
3. **Client-side R2 Presigned PUT URLs**: Use native Web Crypto (`crypto.subtle` HMAC-SHA256) to sign AWS Signature V4 query URLs in ~40 lines with **0 external dependencies**.
4. **Module-Scope Caching**: Cache OAuth JWKS keys (`createRemoteJWKSet` or fetched public keys) and static config at the **module top-level scope** so warm isolate invocations reuse them with zero network hops.

### Native Web Crypto R2 Presigned PUT Generator (`storage.ts`)
```typescript
const encoder = new TextEncoder();

function encodeRfc3986(str: string): string {
  return encodeURIComponent(str).replace(
    /[!'()*]/g,
    (c) => `%${c.charCodeAt(0).toString(16).toUpperCase()}`
  );
}

function toHex(buffer: ArrayBuffer): string {
  const bytes = new Uint8Array(buffer);
  let hex = "";
  for (let i = 0; i < bytes.length; i++) {
    hex += bytes[i].toString(16).padStart(2, "0");
  }
  return hex;
}

async function sha256Hex(message: string): Promise<string> {
  const digest = await crypto.subtle.digest("SHA-256", encoder.encode(message));
  return toHex(digest);
}

async function hmacSha256(key: ArrayBuffer | Uint8Array, message: string): Promise<ArrayBuffer> {
  const cryptoKey = await crypto.subtle.importKey(
    "raw",
    key,
    {name: "HMAC", hash: "SHA-256"},
    false,
    ["sign"]
  );
  return crypto.subtle.sign("HMAC", cryptoKey, encoder.encode(message));
}

export async function createR2PresignedPutUrl(params: {
  accountId: string;
  accessKeyId: string;
  secretAccessKey: string;
  bucketName: string;
  destinationPath: string;
  expiresIn?: number;
}): Promise<string> {
  const {
    accountId,
    accessKeyId,
    secretAccessKey,
    bucketName,
    destinationPath,
    expiresIn = 600,
  } = params;

  const region = "auto";
  const service = "s3";
  const host = `${accountId}.r2.cloudflarestorage.com`;
  const iso = new Date().toISOString().replace(/[-:]/g, "").replace(/\.\d{3}Z$/, "Z");
  const amzDate = iso;
  const dateStamp = iso.slice(0, 8);
  const credentialScope = `${dateStamp}/${region}/${service}/aws4_request`;

  const pathSegments = [bucketName, ...destinationPath.split("/").filter(Boolean)];
  const canonicalUri = `/${pathSegments.map(encodeRfc3986).join("/")}`;

  const queryParams: Array<[string, string]> = [
    ["X-Amz-Algorithm", "AWS4-HMAC-SHA256"],
    ["X-Amz-Credential", `${accessKeyId}/${credentialScope}`],
    ["X-Amz-Date", amzDate],
    ["X-Amz-Expires", String(expiresIn)],
    ["X-Amz-SignedHeaders", "host"],
  ];

  const canonicalQueryString = queryParams
    .map(([k, v]) => `${encodeRfc3986(k)}=${encodeRfc3986(v)}`)
    .join("&");

  const canonicalRequest = [
    "PUT",
    canonicalUri,
    canonicalQueryString,
    `host:${host}\n`,
    "host",
    "UNSIGNED-PAYLOAD",
  ].join("\n");

  const stringToSign = [
    "AWS4-HMAC-SHA256",
    amzDate,
    credentialScope,
    await sha256Hex(canonicalRequest),
  ].join("\n");

  const kDate = await hmacSha256(encoder.encode(`AWS4${secretAccessKey}`), dateStamp);
  const kRegion = await hmacSha256(kDate, region);
  const kService = await hmacSha256(kRegion, service);
  const kSigning = await hmacSha256(kService, "aws4_request");
  const signature = toHex(await hmacSha256(kSigning, stringToSign));

  return `https://${host}${canonicalUri}?${canonicalQueryString}&X-Amz-Signature=${signature}`;
}
```

---

## 2. D1 Hibernation Prevention via Cron Trigger (`minInstances: 1` Equivalent)

Cloudflare D1 runs on Durable Objects backed by SQLite. After periods of inactivity, the Durable Object hibernates and evicts its SQLite B-tree page cache, adding `150–300ms` to the next cold query.

### Solution ($0 Cost — < 0.2% of Free Tier)
Configure a 10-minute Cron Trigger (`*/10 * * * *`) that queries **1 primary-key row from a lightweight table** (not just `SELECT 1`, so the SQLite B-tree storage page cache is also touched).

#### `wrangler.jsonc`
```jsonc
{
  "triggers": {
    "crons": ["*/10 * * * *"]
  },
  "env": {
    "dev": {
      "triggers": { "crons": ["*/10 * * * *"] }
    },
    "release": {
      "triggers": { "crons": ["*/10 * * * *"] }
    }
  }
}
```

#### `src/index.ts`
```typescript
export default {
  fetch: app.fetch,
  async scheduled(_controller: ScheduledController, env: Bindings, ctx: ExecutionContext): Promise<void> {
    ctx.waitUntil(env.DB.prepare("SELECT key FROM app_config LIMIT 1").first());
  },
};
```

---

## 3. Single Round-Trip D1 Pipelining (`db.batch([...])`)

Workers execute at the nearest user edge while the D1 Primary database lives in a single storage region (e.g. APAC). Every sequential `await db.prepare(...).first()` pays a full edge-to-D1 network round-trip (RTT).

### Rules
1. **Combine ownership checks and data reads into a single `db.batch([...])` call** so the Worker only makes **1 network round-trip** to D1.
2. **Use SQL subqueries inside `db.batch([...])`** when a second query depends on a column from `users` (e.g., `WHERE identity = (SELECT provider_id FROM users WHERE id = ?)`).
3. **Atomic transactions**: `db.batch([...])` runs inside an implicit SQLite transaction with automatic rollback on failure. Never manually execute `BEGIN TRANSACTION` or `COMMIT` in D1.

### Example: 1-RTT Ownership Check + List Query
```typescript
const [workspaceRes, logsRes] = await db.batch([
  db.prepare("SELECT 1 AS ok FROM workspaces WHERE id = ? AND user_id = ?").bind(workspaceId, userId),
  db.prepare(
    `SELECT * FROM activity_logs
     WHERE workspace_id = ? AND user_id = ?
     ORDER BY date DESC
     LIMIT ?`
  ).bind(workspaceId, userId, safeLimit),
]);

if (!workspaceRes.results[0]) {
  throw new AppError("Not found", 404, "WORKSPACE_NOT_FOUND");
}
return logsRes.results;
```

---

## 4. Sortable Base62 IDs, Composite DESC Indexes & Cursor Pagination

### 1. Time-Ordered 20-Char Base62 ID Generator
Use an 8-char Base62 millisecond timestamp prefix + 12-char unbiased CSPRNG suffix (rejection sampling `< 248`, `248 = 62 * 4`, eliminating modulo bias). This provides lexicographical chronological ordering and high entropy:
```typescript
const BASE62 = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz";

function encodeBase62Timestamp(ms: number, length: number): string {
  let value = Math.floor(ms);
  const chars = new Array<string>(length);
  for (let i = length - 1; i >= 0; i--) {
    chars[i] = BASE62[value % 62];
    value = Math.floor(value / 62);
  }
  return chars.join("");
}

export function generateId(nowMs: number = Date.now()): string {
  const timePart = encodeBase62Timestamp(nowMs, 8);
  let randomPart = "";
  const buf = new Uint8Array(24);
  while (randomPart.length < 12) {
    crypto.getRandomValues(buf);
    for (let i = 0; i < buf.length && randomPart.length < 12; i++) {
      if (buf[i] < 248) {
        randomPart += BASE62[buf[i] % 62];
      }
    }
  }
  return timePart + randomPart;
}
```

### 2. Composite DESC Indexes for Keyset Cursor Pagination
Always match the index column order and sort direction (`DESC`) to the query's `WHERE` + `ORDER BY` clause so SQLite performs an index range scan (`SEARCH ... USING INDEX`) with zero temporary B-tree sorting:
```sql
CREATE INDEX IF NOT EXISTS idx_media_logs_workspace_date_desc
  ON media_logs(workspace_id, date DESC, created_at DESC, id DESC);

CREATE INDEX IF NOT EXISTS idx_media_logs_workspace_ym_date_desc
  ON media_logs(workspace_id, year_month, date DESC, created_at DESC, id DESC);
```

---

## 5. Verification & Pre-Deploy Checklist

Before deploying a Cloudflare Worker + D1 backend:

1. **Bundle Size Check (< 250 KB)**:
   ```bash
   npx esbuild src/index.ts --bundle --format=esm --platform=browser '--external:node:*' --outfile=/tmp/worker-bundle.js && ls -lh /tmp/worker-bundle.js
   ```
2. **In-Memory SQLite (`node:sqlite`) + `EXPLAIN QUERY PLAN` Test**:
   - Apply all `migrations/*.sql` in alphabetical order against `new DatabaseSync(":memory:")`.
   - Run `EXPLAIN QUERY PLAN <sql>` on every hot query and assert that the plan uses `SEARCH ... USING INDEX` and never `SCAN` (Full Table Scan).
