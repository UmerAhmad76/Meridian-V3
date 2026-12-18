# Meridian 2 · Architecture and validation

## Runtime

The React and TypeScript app is compiled with Vite and Tailwind. FastAPI serves the static build and /api on one origin. SQLAlchemy manages accounts, login sessions, recovery, audit and rate limits. Alembic provides three migration revisions including a baseline for existing Meridian tables. Psycopg pooled SQL handles vector reads, item writes, experiment recording and bulk event processing. PostgreSQL is the authoritative application store.

## Authentication and authorization

- Public registration creates a member. Only the local operator or an existing administrator can provision administrators. Account identifiers are generated server-side. A recommendation or feedback request derives identity from the session. Input models reject undeclared body fields.
- Argon2id uses 64 MiB, three passes and parallelism two. Passwords must contain 12–128 characters. Five failed sign-ins lock an account for ten minutes. Fixed one-minute PostgreSQL counters allow 30 authentication requests per client address, ten login attempts per email and two recovery sends per address. Other API requests default to 300 per client address per minute.
- Access JWTs use HS256 with a random operator secret, a ten-minute expiry and issuer, audience, subject and session checks. Opaque random refresh tokens rotate on use. Only a digest is stored. Sessions have a seven-day absolute lifetime. Every protected request checks the active session and role in PostgreSQL. Logout revokes that session. Recovery and changes to passwords or privileges revoke all sessions.
- Cookies are HttpOnly and SameSite Strict. Secure cookies and HSTS require COOKIE_SECURE=1 on HTTPS. Write endpoints require X-Meridian set to 1 and reject foreign Origin headers. The app restricts hosts, disables cross-origin access by default, checks declared request size, rejects chunked API bodies and applies browser security headers. Validation errors omit submitted secrets.
- Recovery codes contain 40 random bytes, are hashed at rest and can be used once within 15 minutes. Email sends happen in the background. The public recovery response does not reveal registration status. Local operator recovery requires operating-system and database access.
- Application audit rows capture identity and administrative changes. Protect the database and restrict access to backups. Audit records are not immutable. No email ownership verification is enforced during registration.

## Recommendation path

A signed hash encodes product identity, category and title terms into 96 dimensions. Weighted profile updates use a normalized exponential blend with alpha = 1 − 0.84^weight. The weights for view, click, cart and purchase are 1, 2, 4 and 6. New users start with popular and recent items. Newly added products get an immediate content embedding.

Two independent PyTorch towers each apply a linear projection, tanh and another projection. The normalized shopper history before an event predicts the next item against in-batch negatives. AdamW fits both towers for six epochs by default. The seed produced 7,600 training pairs. Serving uses the same exported weights through NumPy, keeping PyTorch out of API inference. A new training run stores weights in PostgreSQL and logs parameters, losses and a JSON artifact via the MLflow tracking client (mlflow-skinny). Inspect the latest ten runs in Admin → Models. Default artifacts live under runtime/mlruns. An optional trusted MLFLOW_TRACKING_URI can replace the local store. No separate tracking process is required.

A per-process FAISS IndexIDMap2 over IndexFlatIP provides exact inner-product retrieval. A PostgreSQL trigger advances a transactional catalog revision. On the next feed request the cache applies committed changes by vector ID and removes hidden products. A model version change forces a full rebuild. Metadata and availability are still queried from PostgreSQL for the shortlist. Initial index loading adds latency. Use soft removal instead of direct SQL deletion.

The shortlist combines 160 nearest neighbors for known users, 130 popular products and 20 recent additions. Exclude products in the last 100 interactions. Keep up to max(80, 4k) top similarities plus popular and fresh candidates. Rank with 74% cosine similarity and 26% normalized log popularity. Re-score greedily with a repeated-category penalty of 0.05 in A or 0.21 in B. B reserves the fourth slot, or the last available requested position on short feeds, for a zero-interaction item if available.

## Streaming and experiments

An event UUID makes retries idempotent. PostgreSQL serializes ingestion per shopper. Committed NOTIFY wakes an ordered consumer with a half-second polling fallback. Batches of up to 256 apply user state, product popularity, item vectors, bucket assignments and processing timestamps atomically. The item update blends 80% prior embedding, 17% content projection and 3% previous shopper context. Rollback preserves pending records. A transaction lock prevents duplicate consumption across worker instances. Model training is an explicit maintenance command. It refreshes projections from content and can block readers during publication and training.

SHA-256 of the run name and user ID fixes the variant. A new experiment archives the old run. An exposure records product IDs, prices, latency, model version and variant. Only an administrator can confirm an attributed cart purchase via HTTP. Receipts enforce a single confirmation per exposure and item. Offline operator imports are trusted. Purchases count at exposure-time prices for 24 hours. Admin confirmation is an analytics operation, not payment verification.

The dashboard reports request click rate and Wilson 95% intervals for the fraction of unique shoppers who click. It flags mean unique-category share below 30%, ranking p95 above 150 ms, B revenue per request more than 5% below A, or fewer than 100 users in either arm. These illustrative guardrails do not declare a winner. Hold list length and model version fixed, choose sample size in advance and allow attribution to mature. Shared model feedback can affect both arms.

## Measured results

Linux, Python 3.12, PostgreSQL 16.2. Pytest passed 27 tests with one AnyIO deprecation warning. Python statement coverage was 83% overall including CLI utilities and tests. The authentication routes and API each measured 95%, identity storage 96%, engine 91%, retrieval and training 100%. The separate Chromium test passed on the compiled app. It covers signup, cart feedback, worker processing, mobile layout, history, theme switching, logout, admin login, purchase confirmation and admin navigation. SMTP transport was mocked. Dependency resolution succeeded in a Windows x64 Python 3.12 pip dry run. Windows execution and live SMTP remain unverified.

The supplied 384-item synthetic seed has 400 shoppers with category-biased behavior. Per shopper, hold out the final 20% in ingestion order and exclude already seen items. Fit only on the earlier events. Evaluate exhaustive top ten retrieval before policy re-ranking.

| Method | Recall@10 | NDCG@10 | Catalog coverage@10 |
|---|---:|---:|---:|
| Weighted popularity | 1.98% | 0.01171 | 3.65% |
| Earlier linear Meridian model | 14.13% | 0.08849 | 97.14% |
| Meridian 2 PyTorch towers | 11.85% | 0.07416 | 96.09% |

The new network beats popularity but trails the previous linear model on this sample. Keep this comparison visible when tuning. Collect representative data, separate validation and final test periods, check global time leakage, evaluate cold cohorts and measure end-to-end policy quality before promotion. Synthetic results cannot establish revenue impact.

The HTTP benchmark used 10,000 synthetic products, a warmed index, one authenticated shopper, 100 requests, four concurrent clients, one API process and one event worker. The runs were short and the host was shared.

| Retrieval | Requests/s | HTTP p50 | HTTP p95 | HTTP p99 | Ranking p95 |
|---|---:|---:|---:|---:|---:|
| FAISS, reloading candidate vectors | 28.71 | 124.21 ms | 242.82 ms | 318.69 ms | 110.99 ms |
| FAISS with cached vectors | 39.75 | 88.34 ms | 166.91 ms | 181.48 ms | 77.79 ms |

Ranking excludes authentication, pool waits, exposure persistence and transport. The 150 ms alert applies to ranking alone. These observations are not a production capacity guarantee.

## Scaling and deployment limits

Run on loopback as shipped. WEB_WORKERS increases API processes. Each process has a separate FAISS index, vector cache, up to 12 Psycopg pool connections and up to 16 ORM pool connections. Leave capacity for training, workers and administration. Keep one active event consumer per database. The revision counter serializes vector changes. Exact search scales linearly, training currently uses memory-resident examples and experiment reports aggregate on demand.

Before external deployment provide TLS, appropriately scoped database credentials, secrets management, host and proxy configuration, email verification, external abuse controls, payment reconciliation, tested backups and an independent security review. The launcher ignores forwarded headers. A reverse proxy needs explicit trusted client-IP handling or its users share one rate limit. For larger workloads evaluate sharded or approximate retrieval against exact recall, partition ordered event processing, separate model building from publication, pre-aggregate metrics, monitor lag and validate mixed traffic over longer periods. The ZIP contains no user credentials or trained private data.
