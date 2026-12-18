# Meridian V3 · Personalized product discovery

Use Python 3.12 and PostgreSQL 16 with UTF-8. This ZIP includes the compiled frontend. Node 22 and npm are only needed for frontend changes, source-only checkouts and verify.cmd. Windows launchers remain at the repository root. Backend code is in `meridian/`, utility commands in `scripts/`, tests in `tests/`, and historical V2 documentation in `docs/`. Its benchmark numbers and test results do not apply to V3.

## Windows setup

1. Extract the complete archive into a new folder. Create empty PostgreSQL databases meridian_v3 and meridian_test with a dedicated local owner. Use pgAdmin or createdb.
2. Run setup.cmd, type meridian_v3 when asked, then select Y for synthetic data and a local administrator. For an existing upgraded database select N for seed.
3. Start start.cmd and keep both terminals open. Visit http://127.0.0.1:8000. For manual setup see docs/V2-README.md, building the web app first with npm --prefix web ci and npm --prefix web run build.
4. Register a member, browse Catalog, save items, filter, then open Security to manage sessions and MFA. The setup key can be entered manually in a time-based authenticator app. Save the eight single-use recovery codes offline. Wait for the next code after enrolling. Password reset does not remove MFA.
5. For integration tests, set MERIDIAN_TEST_URL in .env to a dedicated empty test database URI, then run verify.cmd. It runs the frontend build, Ruff, Pytest and browser checks. Never point this variable at live data. Use a clean local development config for tests. On Linux install dev.txt and Playwright Chromium and run python scripts/check.py.

## Existing V2 data

Use a backup first. Keep the original install and database. Test the migration on a restored copy, stop all writers, preserve JWT_SECRET and any configured MFA_KEY, then run python manage.py init. Migration 004 is forward-only. Existing historical timestamps default to receipt time, which is unsuitable for imported histories that arrived in one batch. For accurate time-based experiments, import source timestamps into a separate fresh dataset. Enable email verification only when SMTP is working.

## Train and validate

Product CSV columns are id,title,category,price_cents. Event CSV columns are eid,uid,item,kind,occurred. Use stable event UUIDs, pseudonymous user IDs and ascending ISO 8601 timestamps with time zones. Allowed kinds are view, click, cart and purchase. The occurred column is optional for legacy data. Keep input files under private-data outside version control.

On a new database without synthetic data, stop the worker, run the following from an activated virtual environment, and restart the worker afterwards.

    python manage.py items private-data/products.csv
    python manage.py events private-data/events.csv
    python manage.py drain
    python manage.py evaluate
    python -m meridian.registry stage
    python -m meridian.registry list

The global 70/15/15 time split keeps timestamp ties together. Validation selects an epoch count and popularity mix by NDCG@10. The final test reports a fixed catalog retrieval benchmark using the interaction prefix before that period. Future product availability is not modeled. The final candidate is refitted on all available rows. Scores refer to the holdout training run, not the refitted artifact. Avoid repeatedly tuning to a fixed test period. Use fresh time windows for subsequent model comparisons. Synthetic seed timestamps are artificial and overlap across shoppers.

The stage command fits offline and logs to MLflow. The PostgreSQL registry holds metadata, training reports and checksummed artifacts. Run python -m meridian.registry promote 1 with your chosen candidate ID. This requires adequate warm-user support and both Recall@10 and NDCG@10 at least as high as the popularity and content baselines. Check the incumbent separately before promotion. Use python -m meridian.registry rollback 1 with an earlier serving version from the deployment history. Rollback restores model weights and recalculates embeddings from current features. The publication transaction can block recommendations during vector updates. Schedule publication for a quiet period and measure it against your own catalog size.

## Operations

GET /live reports process liveness. GET /ready checks model availability and recent worker activity. GET /health keeps its original semantics. Both /api/ and /api/v1/ route to the same handlers. The Operations screen shows daily request statistics, worker heartbeat and candidate comparisons.

For a disposable mixed workload install locust separately and run locust -f load/locustfile.py --host http://127.0.0.1:8000. Use a development database with email verification disabled. Each virtual user creates an account and writes events. Account for the per-address rate limits and report 429s separately. Never run this profile against customer data.

To back up with PostgreSQL client utilities, set PGHOST, PGPORT and PGUSER and use a protected password file. Run python scripts/backup.py meridian_v3 snapshot.dump. Test restoration with python scripts/backup.py meridian_restore snapshot.dump --restore-into-new-db. The target must be new. Store backups encrypted with access restrictions. Back up MFA_KEY separately. Verify row counts, login and recommendation behavior before accepting a restore.

## Hosting checklist

In .env use SMTP_HOST, SMTP_FROM, SMTP_PORT and optional SMTP_USER and SMTP_PASSWORD. SMTP uses STARTTLS. Set REQUIRE_VERIFICATION=1 to require ownership verification in development. For production set APP_ENV=production, COOKIE_SECURE=1, explicit ALLOWED_HOSTS, an independent JWT_SECRET and a stable dedicated MFA_KEY. Generate the latter with python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())". Keep the same key across migrations and restarts. Local fallback derives the encryption key from JWT_SECRET. Configure a permanent MFA_KEY before enrolling real accounts. Losing the key can make accounts inaccessible.

Use deploy/nginx.conf inside your own HTTPS virtual host, configure TRUSTED_PROXY=127.0.0.1 for a same-host proxy, and keep the server on loopback. The example systemd template expects /opt/meridian, a meridian service user and protected /etc/meridian.env. Install as meridian@.service and start instances meridian@serve and meridian@worker. Optional stage.timer and stage.service schedule candidate evaluation. No publication is scheduled. Review mail delivery, resource limits, TLS, privileged access, database backups and recovery before deployment.

## Scope

Release checks on Linux with Python 3.12 and PostgreSQL 16.2 passed 35 Pytest cases (81% overall statement coverage), Chromium workflow, TypeScript/Vite production build, Ruff checks and a V2 migration smoke test. Windows launchers and live SMTP remain unverified. No production load or real-world ML quality claims are made. It retains the two existing account roles, the single ordered event processor and exact FAISS search. It does not include real customer data, third-party product photography, payment processing, automatic public deployment, distributed caching or an independently assessed security guarantee.

## Screenshots

### Homepage
![Meridian homepage](screenshots/homepage.webp)

### Personalized recommendations
![Personalized recommendations](screenshots/recommendations.webp)

### Admin dashboard
![Admin dashboard](screenshots/admin-dashboard.webp)