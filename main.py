"""
Expense Tracker API
-------------------
Production-ready FastAPI backend with:
- SQLite persistence (simple, zero-dep, file-based, survives restarts)
- Idempotent POST via client-supplied idempotency_key (UUID)
- Money stored as INTEGER cents to avoid floating-point errors
- Input validation via Pydantic
- CORS enabled for local frontend dev
"""

from __future__ import annotations

import sqlite3
import uuid
from contextlib import contextmanager
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path
from typing import Annotated, Optional

from fastapi import FastAPI, HTTPException, Query, status
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, field_validator, model_validator

# ── Database ──────────────────────────────────────────────────────────────────

DB_PATH = Path(__file__).parent / "expenses.db"

DDL = """
CREATE TABLE IF NOT EXISTS expenses (
    id              TEXT PRIMARY KEY,
    idempotency_key TEXT UNIQUE,          -- client-supplied; prevents duplicate submissions
    amount_cents    INTEGER NOT NULL,     -- stored in smallest currency unit (paise for INR)
    category        TEXT    NOT NULL,
    description     TEXT    NOT NULL DEFAULT '',
    expense_date    TEXT    NOT NULL,     -- ISO-8601 date string YYYY-MM-DD
    created_at      TEXT    NOT NULL      -- ISO-8601 datetime UTC
);

CREATE INDEX IF NOT EXISTS idx_expenses_category     ON expenses(category);
CREATE INDEX IF NOT EXISTS idx_expenses_expense_date ON expenses(expense_date DESC);
CREATE INDEX IF NOT EXISTS idx_expenses_idempotency  ON expenses(idempotency_key);
"""


def get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")   # better concurrency
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


@contextmanager
def db():
    conn = get_conn()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    with db() as conn:
        conn.executescript(DDL)


# ── Money helpers ──────────────────────────────────────────────────────────────

def amount_to_cents(amount: str | float | Decimal) -> int:
    """Convert a decimal amount string to integer paise (cents).
    e.g. '1234.56' → 123456
    """
    try:
        d = Decimal(str(amount)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except InvalidOperation:
        raise ValueError(f"Invalid amount: {amount!r}")
    if d < 0:
        raise ValueError("Amount must be non-negative")
    return int(d * 100)


def cents_to_decimal(cents: int) -> str:
    """Convert integer paise back to a decimal string with 2dp."""
    return str((Decimal(cents) / 100).quantize(Decimal("0.01")))


# ── Pydantic models ────────────────────────────────────────────────────────────

ALLOWED_CATEGORIES = {
    "Food", "Transport", "Housing", "Health",
    "Entertainment", "Shopping", "Education", "Other",
}


class ExpenseCreate(BaseModel):
    amount: str                     # accept as string to avoid float precision issues
    category: str
    description: str = ""
    date: str                       # YYYY-MM-DD
    idempotency_key: Optional[str] = None   # client-supplied UUID for safe retries

    @field_validator("amount")
    @classmethod
    def validate_amount(cls, v: str) -> str:
        try:
            d = Decimal(str(v)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        except InvalidOperation:
            raise ValueError("amount must be a valid number")
        if d <= 0:
            raise ValueError("amount must be greater than zero")
        if d > Decimal("10000000"):          # sanity ceiling: 1 crore
            raise ValueError("amount exceeds maximum allowed value")
        return str(d)

    @field_validator("category")
    @classmethod
    def validate_category(cls, v: str) -> str:
        if v not in ALLOWED_CATEGORIES:
            raise ValueError(f"category must be one of: {sorted(ALLOWED_CATEGORIES)}")
        return v

    @field_validator("date")
    @classmethod
    def validate_date(cls, v: str) -> str:
        try:
            date.fromisoformat(v)
        except ValueError:
            raise ValueError("date must be in YYYY-MM-DD format")
        return v

    @field_validator("description")
    @classmethod
    def validate_description(cls, v: str) -> str:
        v = v.strip()
        if len(v) > 500:
            raise ValueError("description must be 500 characters or fewer")
        return v

    @field_validator("idempotency_key")
    @classmethod
    def validate_idempotency_key(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return v
        try:
            uuid.UUID(v)
        except ValueError:
            raise ValueError("idempotency_key must be a valid UUID")
        return v


class ExpenseOut(BaseModel):
    id: str
    amount: str           # decimal string
    category: str
    description: str
    date: str
    created_at: str


def row_to_out(row: sqlite3.Row) -> ExpenseOut:
    return ExpenseOut(
        id=row["id"],
        amount=cents_to_decimal(row["amount_cents"]),
        category=row["category"],
        description=row["description"],
        date=row["expense_date"],
        created_at=row["created_at"],
    )


# ── App ────────────────────────────────────────────────────────────────────────

app = FastAPI(title="Expense Tracker API", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],        # tighten in production
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["*"],
)


@app.on_event("startup")
def startup():
    init_db()


# ── Routes ─────────────────────────────────────────────────────────────────────

@app.post(
    "/expenses",
    response_model=ExpenseOut,
    status_code=status.HTTP_201_CREATED,
    summary="Create a new expense",
)
def create_expense(body: ExpenseCreate):
    """
    Idempotent: if `idempotency_key` is provided and matches an existing record,
    the existing record is returned with 201 (safe to retry on network failure).
    """
    expense_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc).isoformat()
    cents = amount_to_cents(body.amount)

    with db() as conn:
        # Idempotency check
        if body.idempotency_key:
            existing = conn.execute(
                "SELECT * FROM expenses WHERE idempotency_key = ?",
                (body.idempotency_key,),
            ).fetchone()
            if existing:
                return row_to_out(existing)

        conn.execute(
            """
            INSERT INTO expenses (id, idempotency_key, amount_cents, category, description, expense_date, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                expense_id,
                body.idempotency_key,
                cents,
                body.category,
                body.description,
                body.date,
                now,
            ),
        )

    with db() as conn:
        row = conn.execute("SELECT * FROM expenses WHERE id = ?", (expense_id,)).fetchone()

    return row_to_out(row)


@app.get(
    "/expenses",
    response_model=list[ExpenseOut],
    summary="List expenses with optional filtering and sorting",
)
def list_expenses(
    category: Annotated[Optional[str], Query(description="Filter by category")] = None,
    sort: Annotated[Optional[str], Query(description="Sort order: date_desc (default)")] = "date_desc",
):
    """
    Returns expenses filtered by category (if provided) and sorted by date descending.
    The total is computed client-side to avoid a separate round-trip.
    """
    if category and category not in ALLOWED_CATEGORIES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Unknown category: {category!r}",
        )

    query = "SELECT * FROM expenses"
    params: list = []

    if category:
        query += " WHERE category = ?"
        params.append(category)

    # Only date_desc is supported per spec; default to it
    query += " ORDER BY expense_date DESC, created_at DESC"

    with db() as conn:
        rows = conn.execute(query, params).fetchall()

    return [row_to_out(r) for r in rows]


@app.get("/categories", summary="List allowed categories")
def list_categories():
    return sorted(ALLOWED_CATEGORIES)


@app.get("/health", summary="Health check")
def health():
    return {"status": "ok"}
