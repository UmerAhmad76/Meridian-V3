# Meridian 2 · Personalized product discovery

A local e-commerce recommendation system for Windows and PostgreSQL. React, TypeScript and Tailwind provide a responsive storefront and an admin workspace. FastAPI serves both the built site and the API. Training runs on CPU with PyTorch. FAISS retrieves candidates. MLflow logs training runs. The project needs neither Docker nor Supabase.

## Quick start on Windows

1. Install 64-bit Python 3.12 with the Windows launcher. Check with `py -3.12 --version`. Keep your local PostgreSQL server running. PostgreSQL 16 was used for testing.
2. In pgAdmin 4, right-click **Databases → Create → Database**. Name it **meridian_v2**. Select a dedicated local database owner if available. Save. To preserve the old project separately, leave the original database unchanged.
3. Extract the whole ZIP to a writable folder, for example C:\Projects\Meridian. Launch **setup.cmd**. The first installation downloads large CPU packages. Use your PostgreSQL port, the exact database name above, the owner role and its database password. The default database prompt says meridian, so type meridian_v2 for this setup. Password input stays hidden.
4. Choose **Y** to seed a fresh database with 384 products, 400 synthetic profiles and 8,000 interactions, then train the model. Choose N if importing real data or upgrading a populated catalog.
5. Choose **Y** to create a dedicated administrator. Use a new email and a unique password of 12–128 characters. No shared default credentials exist.
6. Run **start.cmd**. Keep the API and worker terminals open. Visit [Meridian](http://127.0.0.1:8000). Stop both processes with Ctrl+C before restarting or upgrading.

The compiled web app is included. You need Node.js only to change the frontend or rebuild missing assets after a Git clone. Use Node.js 22 or 24 and npm. From the project root run `npm --prefix web ci` followed by `npm --prefix web run build`. The build performs strict TypeScript checking. After changes, refresh the browser. The Git ignore file excludes builds, credentials, virtual environments, generated ML artifacts and caches.

## Try the complete workflow

- **Member** · Select Get started and create a second account. Registration always creates a member. The first feed uses popularity and recent products. Click a product to inspect it or select Add to record cart interest. Refresh after processing to see an updated feed and recent-item exclusions. My activity shows queued and processed events. Browse and search Catalog. Account edits your name or changes your password. Use the moon button for dark mode.
- **Administrator** · Sign in with the account created in setup. Overview shows current experiments, guardrails and pending cart confirmations from recommendation exposures. Only confirm an externally verified purchase. A confirmation records analytics revenue. There is no payment gateway, checkout or shipment service. Adding a product from general catalog search carries no recommendation attribution.
- **Management** · Products supports creation, editing, price changes and soft removal. Users supports email search, enable/disable and admin grants. Role changes terminate the target user's sessions. Experiments assigns traffic to a new named run. Models shows MLflow IDs, pair counts and training curves. Audit lists account, product, experiment and confirmation changes.

The homepage shelf is an interactive example. Signed-in feeds, catalog, account data and admin charts use PostgreSQL. Seeded training profiles have no sign-in credentials. A new member starts cold.

## Credentials and recovery

The setup helper verifies the database and generates a random JWT signing key in .env. Treat this file as a secret. Restrict its Windows file permissions to the operator. Never commit or share it. System environment variables override .env. A new signing key invalidates access JWTs. Revoke database sessions too if credentials are compromised.

For email delivery set SMTP_HOST, SMTP_PORT, SMTP_FROM and any required SMTP_USER and SMTP_PASSWORD in .env, then restart. The server uses STARTTLS. No external mail service is bundled. Without SMTP, verify the user's identity locally, run `.venv\Scripts\python.exe -m scripts.operator_cli recover` and enter their email. Give the one-time code only to that user. They can enter it at [Reset password](http://127.0.0.1:8000/#reset). Codes expire after 15 minutes. Password changes and resets revoke all existing sessions. Use `.venv\Scripts\python.exe -m scripts.operator_cli admin` to provision another administrator with a new email.

## Manual commands and upgrades

In Command Prompt from the extracted directory run the following. On Linux use python3.12 -m venv .venv and source .venv/bin/activate instead of the first two commands.

~~~bat
py -3.12 -m venv .venv
call .venv\Scripts\activate.bat
python -m pip install -r requirements.txt
python -m scripts.configure
python manage.py init
python manage.py seed
python -m scripts.operator_cli admin
python manage.py serve
~~~

Start `python manage.py worker` in a second activated console. For a previous Meridian database, take a verified backup, stop old processes, configure the new installation for the existing database and run init. Skip seed. Run drain and train, then create the first admin. Alembic adds new identity, index and receipt tables. Legacy string IDs stay separate from registered users. The old anonymous endpoints are retired. The baseline migration is forward-only. Restore the backup to roll back.

## Bring your own catalog

Use a separate empty database initialized with setup option N. CSV files should use UTF-8, headers as below, integer USD cents and pseudonymous user IDs. Send interactions in chronological order. The engine uses insertion sequence. Use one stable UUID per interaction for retries.

~~~csv
id,title,category,price_cents
a1,Studio Headphones,Audio,5900
a2,Wireless Speaker,Audio,3900
t1,Trail Pack,Travel,4500
~~~

~~~csv
eid,uid,item,kind
95ca877e-3bbb-4d7e-9a42-a5f9c5dc3b41,u1,a1,click
b2933e1a-0f55-47c6-a214-ded8d2eed571,u1,a2,cart
~~~

With the virtual environment active, stop the worker during bulk imports and run these commands. Each file commits as one transaction. Split large files into batches of a few thousand rows. Duplicate product IDs are skipped.

~~~sh
python manage.py items products.csv
python manage.py events interactions.csv
python manage.py drain
python manage.py train
~~~

Start both services after training. New products can also be added using POST /api/items. To withdraw a product in pgAdmin use a parameterized equivalent of `UPDATE catalog SET active=false WHERE id='a1';`. Preserve its history. Retrain after large catalog shifts. To compare retrieval quality on a larger event history run `python manage.py evaluate`. It requires at least ten events and at least one unseen held-out target.


## Testing

Run **verify.cmd** after setup. It installs development dependencies and Chromium, runs Ruff and the Python test suite with coverage, then exercises the compiled web app against a temporary schema with its own API and worker. Use a dedicated test database with schema creation rights. Keep the local server running. Avoid custom connection URL options overriding PGOPTIONS. The test harness drops only the randomly named schemas it creates.

~~~sh
python -m pip install -r dev.txt
python -m playwright install chromium
python -m pytest -q --cov=. --timeout=150
python -m tests.browser_test
python -m ruff check .
python -m ruff format --check .
~~~

A missing DATABASE_URL skips database-backed pytest cases. Set CHROMIUM_PATH to an existing browser executable to use that instead of the Playwright download. For a disposable load test only, run `python -m scripts.expand_sample` once on an unmodified 384-item seed before starting the services. This permanently expands the database to 10,000 products. Start both services, then run `python scripts/benchmark.py --clients 4 --requests 100`. This creates an account and logs actual interactions and exposures.

## Troubleshooting

- If authentication to PostgreSQL fails, verify the port and database role in pgAdmin. Existing .env settings are preserved. Edit the file or rename it before rerunning `python -m scripts.configure`.
- On Windows a missing DLL during torch import may require the current Microsoft Visual C++ x64 runtime. Use Python 3.12 x64. CPU wheels come from the PyTorch CPU index.
- If account creation fails, check password length and existing email registrations. Five failed logins lock an account for ten minutes. HTTP 429 indicates a rate limit.
- If recommendations stay unchanged, check the event worker and pending count. Restarting the worker resumes pending records. Empty results can mean all active items have recently been seen.
- A missing web/dist folder means the frontend must be built. Do not open index.html directly. Use the FastAPI URL.
- Use [the administrator API schema](http://127.0.0.1:8000/api/admin/openapi.json) after signing in. Requests that change data must include the X-Meridian header set to 1 and same-origin cookies.

See DESIGN.md for security boundaries, algorithm details, evaluation and load-test results.
