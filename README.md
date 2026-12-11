# CineSeat

CineSeat is a theatre seat-selection and booking application. FastAPI serves
the REST API and a responsive HTML/CSS/JavaScript client locally. In
production, the frontend can be deployed separately to Vercel and configured
to call the Render-hosted API.

## Features

- Four-row, eight-seat layout (rows A-D) populated from `backend/seats.json`.
- Validation of seat IDs, row/seat coordinates, prices, and statuses; invalid
  source records are excluded from the persisted inventory.
- Broken seats remain visible as unavailable inventory and cannot be held.
- Live seat availability, selection totals, and prevention of newly isolated
  available seats when a hold is requested.
- Holds of 1-4 seats for 120 seconds, with confirmation, cancellation, and
  automatic release when expiration is processed.
- Transactional seat claiming to prevent two requests from holding the same
  available seat.
- SQLite persistence for local development and Supabase PostgreSQL for
  production.
- Repeatable, dry-run-first migration of users, holds, and seat state from
  SQLite to PostgreSQL.
- Email/password registration with scrypt password hashes and signed bearer
  tokens.
- A database-backed `/health` endpoint for deployment health checks.

## Technology

- Python, FastAPI, Uvicorn, SQLAlchemy, SQLite, PostgreSQL, and psycopg 3
- Plain HTML, CSS, and JavaScript
- Node.js build script for the static Vercel frontend (no frontend packages)
- pytest and HTTPX for automated tests

Direct Python dependencies are listed in `requirements.txt`.

## Project layout

- `backend/main.py`: application setup, CORS/security headers, static frontend
  mount, and startup database initialization.
- `backend/auth.py`: password hashing and signed access token helpers.
- `backend/routes.py`: REST endpoints and request validation.
- `backend/database.py`, `backend/models.py`: SQLite/PostgreSQL connection
  setup and ORM schema.
- `backend/validation.py`, `backend/seat_service.py`: source layout validation
  and safe seat access.
- `backend/hold_service.py`: transactional holds, expiration, confirmation,
  cancellation, and lonely-seat checks.
- `backend/seats.json`: original source layout. It is not rewritten by
  validation; see [DATA_ISSUES.md](DATA_ISSUES.md).
- `frontend/`: browser interface and styles.
- `scripts/build-frontend.mjs`: builds the Vercel static site and injects its
  environment-configured API origin.
- `scripts/migrate_sqlite_to_postgres.py`: dry-run-first SQLite-to-PostgreSQL
  data copy.
- `tests/`: API, validation, expiration, lonely-seat, and concurrency tests.
- [DECISIONS.md](DECISIONS.md): implementation decisions.
- [AI_USAGE.md](AI_USAGE.md): disclosure of AI assistance.

## Install and run

From the project root, create and activate a virtual environment, install
dependencies, generate a development-only signing key, and run the API:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
$env:CINESEAT_AUTH_SECRET = (python -c "import secrets; print(secrets.token_urlsafe(48))")
python -m uvicorn backend.main:app --reload
```

Open `http://127.0.0.1:8000` for the frontend, `/docs` for interactive API
documentation, or `/health` for the database readiness check. The FastAPI
application serves the local frontend and API from the same origin. The
frontend's `config.js` defaults to relative API paths locally.

On startup the backend validates its auth key, creates missing database
tables, migrates older SQLite seat constraints, and adds validated seat IDs
without overwriting existing seat states. The default database is
`cineseat.db` in the project working directory. To use a non-default database,
set `DATABASE_URL` before starting Uvicorn. PostgreSQL URLs use psycopg 3 and
disable automatic prepared statements for Supabase pooler compatibility.

Run the automated tests from the project root:

```powershell
python -m pytest
```

For a separate frontend build, set `CINESEAT_API_URL` to the HTTPS origin of a
running CineSeat API and run `npm run build`. The generated static site is
written to `dist/`; it contains no backend secret.

## Authentication and API

### `GET /seats`

Returns validated persisted seats, ordered by row and seat number. This request
also processes expired holds. Requires a valid bearer token.

```http
GET /seats
Authorization: Bearer <accessToken>
```

```json
{
  "seats": [
    {"id": "B1", "row": "B", "seat": 1, "price": 400.0, "status": "AVAILABLE"}
  ]
}
```

Seat statuses are `AVAILABLE`, `BROKEN`, `HOLD`, or `SOLD`. `BROKEN` seats are
known inventory but are not bookable.

### `POST /auth/register` and `POST /auth/login`

Register with an email and a password of 12-1024 characters, or log in with
the same credentials. Email addresses are normalized to lowercase. Passwords
are stored using salted scrypt hashes and are never returned by the API.

```json
{"email": "you@example.com", "password": "a-long-unique-password"}
```

Both endpoints return an access token:

```json
{"accessToken": "...", "tokenType": "bearer", "expiresIn": 3600}
```

The token is signed with `CINESEAT_AUTH_SECRET`, expires after one hour, and
must be sent in the `Authorization: Bearer <accessToken>` header. The browser
keeps it in tab-scoped session storage. Sign in again after it expires.
Authentication responses use `Cache-Control: no-store`.

### `GET /health`

Public readiness endpoint used by Render. It checks that the configured
database is reachable and returns `{"status": "ok"}` on success, or a generic
503 response without leaking database details.

### `POST /holds`

Creates a hold and returns HTTP 201. The body must contain only `seatIds`, with
1-4 unique seat IDs in canonical uppercase form such as `B1`. IDs must be
available in the database, and all requested seats must pass the affected-row
integrity and lonely-seat checks. Requires authentication.

```http
POST /holds
Authorization: Bearer <accessToken>
Content-Type: application/json

{"seatIds": ["B1", "B2"]}
```

```json
{"holdId": "8b6f558a-58b6-4b79-bf68-f3db46d429b3", "expiresAt": "2026-12-10T05:00:00Z"}
```

### `POST /holds/{holdId}/confirm`

Confirms the caller's active, unexpired hold and changes its seats to `SOLD`.
Requires authentication and returns HTTP 200 with
`{"holdId": "...", "status": "CONFIRMED"}`.

### `DELETE /holds/{holdId}`

Cancels the caller's active hold and releases its seats to `AVAILABLE`.
Requires authentication and returns HTTP 204 with no response body. A user
cannot confirm or cancel another account's hold; attempts return HTTP 403.
Deleting a hold already cancelled by the same caller also returns 204.

### Common errors

Errors use FastAPI's `detail` object with a machine-readable `code` and
human-readable `message`.

| HTTP | Meaning |
| --- | --- |
| 400 | Invalid credentials payload, malformed body or IDs, invalid seat count, incomplete row, or a request that would create a lonely seat. |
| 401 | Missing, invalid, or expired bearer token; or invalid login credentials. |
| 403 | The hold belongs to another account. |
| 404 | The hold ID is not found. |
| 409 | A seat is missing or unavailable, the hold is no longer active, or its seats cannot be changed. |
| 410 | The hold has expired. |

## Configuration and deployment

The backend and deployment build read these environment variables. A blank
names-only template is available in [.env.example](.env.example); the app does
not load that file automatically.

| Variable | Required | Purpose |
| --- | --- | --- |
| `CINESEAT_AUTH_SECRET` | Yes | At least 32 bytes of cryptographically random key material used to sign access tokens. Never expose it to Vercel or frontend code. |
| `CINESEAT_ENV` | No locally; Render sets `production` | Prevents production startup from silently falling back to SQLite. |
| `DATABASE_URL` | Required on Render | SQLAlchemy URL. Local default is `sqlite:///./cineseat.db`; production uses the Supabase PostgreSQL URL with SSL. |
| `CINESEAT_CORS_ORIGINS` | Production | Comma-separated exact frontend origins, e.g. `https://<your-vercel-domain>`. Wildcards are rejected. |
| `CINESEAT_API_URL` | Vercel build | HTTPS origin of the Render API; injected into the built frontend. This is a public URL, not a secret. |
| `SQLITE_SOURCE_URL` | One-time migration | SQLite URL to copy; defaults to `sqlite:///./cineseat.db`. Not used by the running API. |

Generate a local secret (do not commit it) and run the app:

```powershell
$env:CINESEAT_AUTH_SECRET = (python -c "import secrets; print(secrets.token_urlsafe(48))")
python -m uvicorn backend.main:app --reload
```

The application fails startup if the signing secret is missing or shorter than
32 bytes. Keep it private and stable across restarts; rotating it invalidates
all outstanding access tokens. `CINESEAT_ENV=production` requires a PostgreSQL
`DATABASE_URL`; PostgreSQL connections require SSL and use psycopg 3 with
automatic prepared statements disabled. `PORT` is supplied by Render. If
`CINESEAT_ENV` is unset locally, the app defaults to SQLite.

### SQLite-to-Supabase migration

The migration script copies `users`, `holds`, and `seats` in foreign-key-safe
order. It preserves IDs, password hashes, seat states, and hold expirations.
The default invocation is read-only and prints a dry-run plan. Existing
destination rows are never overwritten: identical rows are skipped, while a
different row with the same primary key stops the migration. `--apply` creates
missing tables and inserts all pending rows in one transaction; rerunning it
is safe.

1. Back up the SQLite database and stop the local app so bookings do not change
   during the copy.
2. In Supabase, create a project and use **Connect** to obtain a PostgreSQL
   connection string. For a persistent Render service on an IPv4-only network,
   choose the **Session pooler**; use a direct connection if the service can
   reach Supabase over IPv6 (or the project has IPv4 enabled). Use the exact
   dashboard-provided host, port, and username, and require SSL. The session
   pooler URL has the form
   `postgresql://<pooler-user>:<password>@<pooler-host>:5432/postgres?sslmode=require`.
   Keep the real URL private and URL-encode special characters in credentials.
   See Supabase's
   [connection guide](https://supabase.com/docs/guides/database/connecting-to-postgres).
3. Set the source and destination only in the local shell:

   ```powershell
   $env:SQLITE_SOURCE_URL = "sqlite:///./cineseat.db"
   $env:DATABASE_URL = "<Supabase PostgreSQL connection URL>"
   python .\scripts\migrate_sqlite_to_postgres.py
   python .\scripts\migrate_sqlite_to_postgres.py --apply
   ```

4. Verify the reported row counts and booking/seat states in Supabase before
   switching the Render service to this `DATABASE_URL`. Do not start the
   production app against a seeded/empty target before migration: the app
   seeds missing seats at startup, and the migration intentionally refuses to
   overwrite conflicting destination state.

The script does not delete or modify the SQLite source. A data migration is
not a continuous sync; take the source app offline for the final copy and
retain the source backup until production data is verified. Legacy holds
whose user IDs predate account authentication remain in the database, but
cannot be claimed by an unrelated authenticated account.

### Render backend

`render.yaml` defines a Python web service, `uvicorn backend.main:app
--host 0.0.0.0 --port $PORT`, `/health` check, generated auth secret,
`CINESEAT_ENV=production`, and manual `DATABASE_URL` and CORS values.
Automatic deploys are disabled. Create the Render service from the Blueprint
and set `DATABASE_URL` to the SSL-enabled Supabase URL. Use the Supabase
Session pooler for an IPv4-only Render service, or the direct connection when
Render can reach the project's IPv6 endpoint. Render's filesystem is not used
for production data; Supabase provides durable storage, so no Render disk is
required.

Render's environment variables must include `CINESEAT_AUTH_SECRET`,
`DATABASE_URL`, and `CINESEAT_CORS_ORIGINS`. The secret is generated by the
Blueprint. Use the actual Vercel origin for CORS, without a trailing slash,
comma-separated if multiple trusted frontend origins are needed. Auth uses
bearer tokens rather than cookies, so CORS allows `Authorization` and
`Content-Type` headers without enabling credentialed cross-origin requests.

### Vercel frontend

`vercel.json` runs `npm run build` and publishes `dist/`. Set the Vercel
environment variable `CINESEAT_API_URL` to the actual HTTPS origin of the
Render service before building. The build validates the origin and embeds
only that public API address in `dist/config.js`; it does not include
credentials. The browser calls Render directly, so configure
`CINESEAT_CORS_ORIGINS` on Render to the exact deployed Vercel origin.

### Deployment sequence and live URLs

1. Create a Supabase project and complete the SQLite migration above.
2. Manually create the Render service from `render.yaml`; set its
   `DATABASE_URL` to the migrated Supabase URL and confirm the generated
   `CINESEAT_AUTH_SECRET`.
3. After Render is live, copy its actual HTTPS service origin into Vercel's
   `CINESEAT_API_URL` environment variable.
4. Deploy the Vercel project manually. Copy the actual Vercel origin into
   Render's `CINESEAT_CORS_ORIGINS` and restart/redeploy the backend.
5. Verify the Vercel URL, `GET /health`, registration/login, seat refresh,
   hold, confirmation, and cancellation before announcing the deployment.

No Render or Vercel deployment has been performed, so no live application URLs
are available yet. Do not treat the documentation's local URLs as production
URLs.

### Existing database note

The `users` table is created on startup without deleting existing seats or
holds. Previous holds used arbitrary caller-supplied IDs, which cannot be
securely mapped to registered accounts automatically. Existing holds are not
claimable through the new authentication system; allow active legacy holds to
expire before cutover, and handle historical ownership records separately if
they must be retained for account access.

## Database schema

SQLAlchemy creates three tables in SQLite or PostgreSQL:

- **`seats`**: `id` primary key; `row`; `seat_number`; `price` (`Numeric`,
rupees); `status`; and nullable `hold_id` referencing `holds.id`. The
  row/seat coordinate is unique. Seat number must be positive, price
non-negative, and status one of `AVAILABLE`, `BROKEN`, `HOLD`, or `SOLD`.
- **`holds`**: UUID `id` primary key; `user_id`; `status`; `seat_count` (1-4);
  and `expires_at`. Hold statuses are `ACTIVE`, `CONFIRMED`, `CANCELLED`, or
  `EXPIRED`.
- **`users`**: account `id`; unique, normalized `email`; and a salted scrypt
  `password_hash`.

The selected database is the source of current availability after initial
seeding. New validated seat IDs in `backend/seats.json` are added on startup,
while existing seat states and records are preserved. SQLite remains the local
default; Render uses Supabase PostgreSQL through `DATABASE_URL`. The frontend
calls relative API paths locally. Its Vercel build uses `CINESEAT_API_URL`
and requires the backend's exact-origin CORS allowlist.

Startup creates missing tables, but the project does not yet include a general
schema migration framework. Future schema changes to an existing production
database require an explicit compatible migration.

## Booking, expiration, and concurrency

1. The browser retrieves `/seats`, lets the user select up to four available
   seats, and refreshes availability every 2.5 seconds.
2. `POST /holds` validates the request and affected row, creates an `ACTIVE`
   hold, and conditionally changes each requested seat from `AVAILABLE` to
   `HOLD` in one transaction. If any seat cannot be claimed or a new lonely
   seat would result, the transaction is rejected and no partial hold remains.
3. Confirmation changes the held seats to `SOLD` and the hold to `CONFIRMED`.
   Cancellation changes the hold to `CANCELLED` and releases the seats.
4. A hold expires 120 seconds after creation. Expiration is evaluated in UTC
   and processed during seat listing, hold creation, confirmation, and
   cancellation; there is no separate background expiration worker. Expired
   holds become `EXPIRED` and their held seats are released. Confirmation
   after expiry is rejected.
5. Concurrent requests claim only rows still marked `AVAILABLE`. The
   transaction that cannot claim all requested seats rolls back and returns
   HTTP 409. Requests for distinct seats may both succeed.

The source dataset contains validation issues that affect which seats can be
seeded and held. See [DATA_ISSUES.md](DATA_ISSUES.md) before relying on its
inventory.


## Deployment Status and Known Issues

### Completed
- Backend successfully deployed on Render.
- Public GitHub repository available.
- Frontend build successfully completed on Vercel.

### Known Issue
The Vercel frontend is currently experiencing a connectivity issue when communicating with the Render backend. Login and registration requests are not working as expected.

### Intended Approach
The remaining issue involves investigating the frontend-backend integration, including API configuration and CORS settings. The deployment will be retested after resolving the issue.

The project is submitted in its current state, with the remaining issue documented transparently.