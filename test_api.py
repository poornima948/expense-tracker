"""
Tests for Expense Tracker API
Run with: pytest test_api.py -v
"""

import uuid
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

# Use an in-memory-style temp DB for tests
import os, tempfile, sys

sys.path.insert(0, os.path.dirname(__file__))

# Redirect DB to a temp file before importing app
_tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
os.environ["TEST_DB"] = _tmp.name

import main as app_module
app_module.DB_PATH = type("P", (), {"__truediv__": lambda s, x: _tmp.name})()  # noqa
# Simpler: just override the path
from pathlib import Path
app_module.DB_PATH = Path(_tmp.name)
app_module.init_db()

from main import app

client = TestClient(app)


# ── Helpers ────────────────────────────────────────────────────────────────────

def make_expense(**kwargs):
    defaults = {
        "amount": "150.00",
        "category": "Food",
        "description": "Lunch",
        "date": "2024-05-01",
    }
    defaults.update(kwargs)
    return client.post("/expenses", json=defaults)


# ── Creation ───────────────────────────────────────────────────────────────────

class TestCreateExpense:
    def test_creates_successfully(self):
        r = make_expense()
        assert r.status_code == 201
        data = r.json()
        assert data["amount"] == "150.00"
        assert data["category"] == "Food"
        assert data["id"]

    def test_amount_stored_as_decimal_string(self):
        r = make_expense(amount="99.99")
        assert r.json()["amount"] == "99.99"

    def test_rejects_negative_amount(self):
        r = make_expense(amount="-10")
        assert r.status_code == 422

    def test_rejects_zero_amount(self):
        r = make_expense(amount="0")
        assert r.status_code == 422

    def test_rejects_invalid_category(self):
        r = make_expense(category="Gambling")
        assert r.status_code == 422

    def test_rejects_invalid_date(self):
        r = make_expense(date="not-a-date")
        assert r.status_code == 422

    def test_description_optional(self):
        r = make_expense(description="")
        assert r.status_code == 201

    def test_description_too_long(self):
        r = make_expense(description="x" * 501)
        assert r.status_code == 422


class TestIdempotency:
    def test_same_key_returns_same_record(self):
        key = str(uuid.uuid4())
        r1 = make_expense(idempotency_key=key, amount="200.00")
        r2 = make_expense(idempotency_key=key, amount="200.00")
        assert r1.status_code == 201
        assert r2.status_code == 201
        assert r1.json()["id"] == r2.json()["id"]

    def test_duplicate_without_key_creates_two_records(self):
        # Without idempotency key, each call creates a new record
        before = len(client.get("/expenses").json())
        make_expense(amount="111.00")
        make_expense(amount="111.00")
        after = len(client.get("/expenses").json())
        assert after == before + 2

    def test_invalid_idempotency_key_rejected(self):
        r = make_expense(idempotency_key="not-a-uuid")
        assert r.status_code == 422


# ── Listing & Filtering ────────────────────────────────────────────────────────

class TestListExpenses:
    def setup_method(self):
        # Clean slate per test class via unique descriptions
        pass

    def test_returns_list(self):
        r = client.get("/expenses")
        assert r.status_code == 200
        assert isinstance(r.json(), list)

    def test_filter_by_category(self):
        key_food = str(uuid.uuid4())
        key_transport = str(uuid.uuid4())
        make_expense(category="Food", idempotency_key=key_food)
        make_expense(category="Transport", idempotency_key=key_transport)

        food = client.get("/expenses?category=Food").json()
        assert all(e["category"] == "Food" for e in food)

        transport = client.get("/expenses?category=Transport").json()
        assert all(e["category"] == "Transport" for e in transport)

    def test_invalid_category_filter_rejected(self):
        r = client.get("/expenses?category=InvalidCat")
        assert r.status_code == 422

    def test_sorted_newest_first(self):
        make_expense(date="2023-01-01")
        make_expense(date="2024-12-31")
        make_expense(date="2024-06-15")

        expenses = client.get("/expenses").json()
        dates = [e["date"] for e in expenses]
        assert dates == sorted(dates, reverse=True)


# ── Money precision ────────────────────────────────────────────────────────────

class TestMoneyHandling:
    def test_subpaise_rounds_correctly(self):
        # 0.005 should round to 0.01
        r = make_expense(amount="0.005")
        assert r.status_code == 201
        assert r.json()["amount"] == "0.01"

    def test_large_amount(self):
        r = make_expense(amount="9999999.99")
        assert r.status_code == 201
        assert r.json()["amount"] == "9999999.99"

    def test_amount_to_cents_precision(self):
        from main import amount_to_cents
        assert amount_to_cents("1.99") == 199
        assert amount_to_cents("100") == 10000
        assert amount_to_cents("0.10") == 10

    def test_cents_to_decimal_precision(self):
        from main import cents_to_decimal
        assert cents_to_decimal(199) == "1.99"
        assert cents_to_decimal(10000) == "100.00"
        assert cents_to_decimal(10) == "0.10"
