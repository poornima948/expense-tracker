# Expense Tracker

A minimal, production-quality full-stack expense tracking application.

---

## Live Demo & Repository

> Deploy instructions below. Run locally in under 2 minutes.

---

## Quick Start

### Backend

```bash
cd backend
pip install fastapi uvicorn python-multipart
uvicorn main:app --reload --port 8000
```

API will be live at: `http://localhost:8000`  
Interactive docs: `http://localhost:8000/docs`

### Frontend

```bash
cd frontend
# Any static file server works:
python -m http.server 3000
# Then open http://localhost:3000
```

Or simply open `frontend/index.html` directly in a browser (CORS is open for local dev).

### Tests

```bash
cd backend
pip install pytest httpx
pytest test_api.py -v
```

---

## Project Structure

```
expense-tracker/
├── backend/
│   ├── main.py          # FastAPI app — API routes, validation, DB layer
│   ├── test_api.py      # 19 unit + integration tests
│   └── expenses.db      # SQLite file (auto-created on first run)
├── frontend/
│   └── index.html       # Single-file frontend (vanilla JS, no build step)
└── README.md
```

---

## API Reference

### `POST /expenses`

Create a new expense. Idempotent when `idempotency_key` is supplied.

**Request body:**
```json
{
  "amount":          "150.00",
  "category":        "Food",
  "description":     "Lunch at Sharma's",
  "date":            "2024-05-15",
  "idempotency_key": "550e8400-e29b-41d4-a716-446655440000"
}
```

**Response `201`:**
```json
{
  "id":          "a1b2c3...",
  "amount":      "150.00",
  "category":    "Food",
  "description": "Lunch at Sharma's",
  "date":        "2024-05-15",
  "created_at":  "2024-05-15T10:30:00+00:00"
}
```

### `GET /expenses`

Query parameters:
- `category` — filter by category name
- `sort=date_desc` — sort newest first (default)

### `GET /categories`

Returns the list of allowed category names.

### `GET /health`

Simple health check. Returns `{"status": "ok"}`.

---

## Key Design Decisions

### 1. Money stored as integer paise (cents)

**Problem:** Floating-point arithmetic is wrong for money. `0.1 + 0.2 !== 0.3` in IEEE 754.

**Decision:** Store `amount` as `INTEGER` in the database representing the smallest currency unit (paise). Convert to/from decimal strings at the API boundary using Python's `Decimal` with `ROUND_HALF_UP`.

```
₹150.75  →  stored as  15075  →  returned as  "150.75"
```

The frontend also sums using integer paise arithmetic before displaying totals, for the same reason.

### 2. Idempotent POST via client-supplied UUID

**Problem:** Users on unreliable networks (mobile, slow connections) may submit a form, see a timeout, and click Submit again — creating duplicate expenses.

**Decision:** The frontend generates a UUID per form "session" (stored in `sessionStorage`) and sends it as `idempotency_key`. The backend checks this key before inserting:
- If the key already exists → return the existing record (no duplicate)
- After a successful submission → the frontend rotates to a new UUID

This means: page reload mid-submit = safe. Double-click = safe. Network retry = safe.

### 3. SQLite as the persistence layer

**Why SQLite over in-memory / JSON file / Postgres:**

| Option | Pros | Cons |
|---|---|---|
| In-memory | Zero setup | Lost on restart |
| JSON file | Simple | No atomic writes, concurrent-write corruption |
| SQLite | File-based, ACID, zero-dep, survives restarts | Single-writer (fine here) |
| Postgres | Production-grade | Requires a server, overkill for this scope |

SQLite with `WAL` journal mode gives ACID guarantees and is appropriate for a personal finance tool with low concurrency. Migrating to Postgres later requires only changing the connection string and swapping `sqlite3` for `psycopg2` — the SQL is standard.

### 4. Amount validated and accepted as a string

The API accepts `amount` as a string (not a float) in the JSON body. This prevents the JSON parser from silently converting `"99.99"` to a float `99.98999999...` before our validation even runs. The Pydantic model converts it to `Decimal` for validation, then stores as integer cents.

### 5. Category as an allowlist (not free-text)

Free-text categories create a data quality problem immediately: "food", "Food", "FOOD", "foood" are all different values that break filtering and aggregation. An allowlist with 8 sensible defaults keeps the data clean. The same list is served from `GET /categories` so the frontend and backend stay in sync — no hardcoding.

### 6. Vanilla JS frontend (no framework, no build step)

For a small, self-contained assignment submission, a single `index.html` with vanilla JS is:
- Zero dependencies (nothing to `npm install`, nothing to break)
- Instantly runnable (open in browser or any static server)
- Easier to read and evaluate

The idempotency logic, skeleton loading states, error handling, and summary calculations are all implemented without a framework. If this were extended, React/Vue would be the natural next step.

---

## Trade-offs Made (Given the Timebox)

### What I did
- Full idempotency for safe retries and double-clicks
- Correct money arithmetic (integer paise, not floats)
- Input validation on both frontend and backend
- Loading skeleton states and toast notifications
- Category summary panel
- 19 automated tests covering creation, idempotency, filtering, sorting, and money precision
- WAL mode SQLite for better concurrency

### What I intentionally did not do

**Authentication / multi-user support**  
The spec describes a personal tool. Adding auth would double the scope and obscure the core logic being evaluated. A real deployment would add JWT or session-based auth as a thin middleware layer.

**Pagination**  
Not needed at personal-finance scale (hundreds of expenses). If the list grew to thousands, cursor-based pagination on `GET /expenses` would be the right addition.

**Edit / Delete expenses**  
Not in the acceptance criteria. The data model is append-only by design — this is actually a good default for financial records (audit trail). Soft-delete via an `is_deleted` column would be the right approach when needed.

**Migrations (Alembic)**  
The schema is created via `CREATE TABLE IF NOT EXISTS` on startup. For a production system, Alembic migrations would manage schema evolution. Skipped here because there's only one schema version.

**HTTPS / production CORS**  
CORS is open (`allow_origins=["*"]`). In production, this would be locked to the specific frontend domain.

**Docker / deployment config**  
Kept out to avoid scope creep. A `Dockerfile` + `docker-compose.yml` would be the obvious next step for deployment.

---

## Acceptance Criteria Checklist

| # | Criteria | Status |
|---|---|---|
| 1 | Create expense with amount, category, description, date | ✅ |
| 2 | View list of expenses | ✅ |
| 3 | Filter by category | ✅ |
| 4 | Sort by date, newest first | ✅ |
| 5 | Total of currently visible expenses | ✅ |
| — | Idempotent POST (safe retries, double-submit) | ✅ |
| — | Loading & error states in UI | ✅ |
| — | Basic input validation (frontend + backend) | ✅ |
| — | Category summary view | ✅ |
| — | Automated tests (19 passing) | ✅ |
