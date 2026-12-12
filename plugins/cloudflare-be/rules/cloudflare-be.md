---
trigger: model_decision
description: "Production architecture and performance guardrails for Cloudflare Workers, D1, R2, and Hono backends."
---
# Cloudflare Backend Architecture Guardrails

When designing, implementing, reviewing, or debugging a Cloudflare Workers + D1 + R2 + Hono backend, apply the `cloudflare-be-architecture` skill alongside the official `cloudflare` plugin:

1. **< 250 KB Bundle & Zero AWS SDK**: Never install or bundle `@aws-sdk/client-s3` or `@aws-sdk/s3-request-presigner`. Use native R2 bindings (`env.MEDIA_BUCKET`) server-side and native Web Crypto (`crypto.subtle`) SigV4 for client presigned PUT URLs. Cache JWKS and static config at module scope.
2. **D1 Hibernation Prevention**: Configure a 10-minute Cron Trigger (`*/10 * * * *`) querying 1 indexed row from a lightweight table so the Durable Object SQLite page cache stays warm.
3. **1-RTT D1 Pipelining**: Combine ownership checks and reads/writes into a single `db.batch([...])` call with SQL subqueries where needed. Never issue sequential D1 round-trips on hot paths or manual `BEGIN TRANSACTION`/`COMMIT`.
4. **Sortable Base62 IDs & Composite DESC Indexes**: Use 20-char time-ordered Base62 IDs and match `CREATE INDEX` column order + `DESC` direction to `WHERE` + `ORDER BY` for keyset cursor pagination.
5. **Pre-Deploy Verification**: Verify bundle size (`esbuild` `< 250 KB`) and run `EXPLAIN QUERY PLAN` against `node:sqlite` `:memory:` migrations to confirm `SEARCH ... USING INDEX` with zero `SCAN`.
