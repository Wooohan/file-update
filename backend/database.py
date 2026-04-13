"""Census schema database layer using psycopg2.

Handles carrier records sourced from the company census with JSONB metadata,
indexed lookups by DUNS/state/name, and upsert/search/delete operations.
"""

from __future__ import annotations

import os
from contextlib import contextmanager
from typing import Any, Generator

import psycopg2
import psycopg2.extras
from psycopg2.extensions import connection as PgConnection, cursor as PgCursor

# ---------------------------------------------------------------------------
# DDL
# ---------------------------------------------------------------------------

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS carriers (
    id              SERIAL PRIMARY KEY,
    duns_number     VARCHAR(9)   NOT NULL UNIQUE,
    company_name    TEXT         NOT NULL,
    state           CHAR(2)      NOT NULL,
    city            TEXT,
    address         TEXT,
    zip_code        VARCHAR(10),
    phone           VARCHAR(20),
    website         TEXT,
    employee_count  INTEGER,
    annual_revenue  BIGINT,
    insurance       JSONB        NOT NULL DEFAULT '{}',
    metadata        JSONB        NOT NULL DEFAULT '{}',
    created_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_carriers_duns    ON carriers (duns_number);
CREATE INDEX IF NOT EXISTS idx_carriers_state   ON carriers (state);
CREATE INDEX IF NOT EXISTS idx_carriers_name    ON carriers USING gin (to_tsvector('english', company_name));
CREATE INDEX IF NOT EXISTS idx_carriers_ins_gin ON carriers USING gin (insurance);
CREATE INDEX IF NOT EXISTS idx_carriers_meta_gin ON carriers USING gin (metadata);

CREATE OR REPLACE FUNCTION set_updated_at()
RETURNS TRIGGER LANGUAGE plpgsql AS $$
BEGIN
    NEW.updated_at = NOW();
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_carriers_updated_at ON carriers;
CREATE TRIGGER trg_carriers_updated_at
    BEFORE UPDATE ON carriers
    FOR EACH ROW EXECUTE FUNCTION set_updated_at();
"""


# ---------------------------------------------------------------------------
# Connection helpers
# ---------------------------------------------------------------------------

def get_dsn() -> str:
    """Build a libpq DSN from environment variables."""
    return (
        f"host={os.environ['DB_HOST']} "
        f"port={os.environ.get('DB_PORT', '5432')} "
        f"dbname={os.environ['DB_NAME']} "
        f"user={os.environ['DB_USER']} "
        f"password={os.environ['DB_PASSWORD']} "
        f"sslmode={os.environ.get('DB_SSLMODE', 'require')}"
    )


def create_connection() -> PgConnection:
    conn = psycopg2.connect(get_dsn(), cursor_factory=psycopg2.extras.RealDictCursor)
    conn.autocommit = False
    return conn


@contextmanager
def get_cursor(conn: PgConnection) -> Generator[PgCursor, None, None]:
    cur = conn.cursor()
    try:
        yield cur
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        cur.close()


# ---------------------------------------------------------------------------
# Schema initialisation
# ---------------------------------------------------------------------------

def init_schema(conn: PgConnection) -> None:
    """Create tables, indexes, and triggers if they do not already exist."""
    with get_cursor(conn) as cur:
        cur.execute(SCHEMA_SQL)


# ---------------------------------------------------------------------------
# CRUD operations
# ---------------------------------------------------------------------------

def upsert_carrier(conn: PgConnection, carrier: dict[str, Any]) -> dict[str, Any]:
    """Insert or update a single carrier row keyed by duns_number.

    Returns the full row after upsert.
    """
    sql = """
        INSERT INTO carriers (
            duns_number, company_name, state, city, address, zip_code,
            phone, website, employee_count, annual_revenue, insurance, metadata
        ) VALUES (
            %(duns_number)s, %(company_name)s, %(state)s, %(city)s, %(address)s,
            %(zip_code)s, %(phone)s, %(website)s, %(employee_count)s,
            %(annual_revenue)s,
            %(insurance)s::jsonb, %(metadata)s::jsonb
        )
        ON CONFLICT (duns_number) DO UPDATE SET
            company_name   = EXCLUDED.company_name,
            state          = EXCLUDED.state,
            city           = EXCLUDED.city,
            address        = EXCLUDED.address,
            zip_code       = EXCLUDED.zip_code,
            phone          = EXCLUDED.phone,
            website        = EXCLUDED.website,
            employee_count = EXCLUDED.employee_count,
            annual_revenue = EXCLUDED.annual_revenue,
            insurance      = EXCLUDED.insurance,
            metadata       = EXCLUDED.metadata
        RETURNING *
    """
    params = {
        "duns_number":    carrier["duns_number"],
        "company_name":   carrier["company_name"],
        "state":          carrier["state"],
        "city":           carrier.get("city"),
        "address":        carrier.get("address"),
        "zip_code":       carrier.get("zip_code"),
        "phone":          carrier.get("phone"),
        "website":        carrier.get("website"),
        "employee_count": carrier.get("employee_count"),
        "annual_revenue": carrier.get("annual_revenue"),
        "insurance":      psycopg2.extras.Json(carrier.get("insurance", {})),
        "metadata":       psycopg2.extras.Json(carrier.get("metadata", {})),
    }
    with get_cursor(conn) as cur:
        cur.execute(sql, params)
        return dict(cur.fetchone())


def bulk_upsert_carriers(
    conn: PgConnection, carriers: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Upsert a batch of carriers in a single transaction.

    Uses execute_values for efficiency; returns all upserted rows.
    """
    if not carriers:
        return []

    rows = [
        (
            c["duns_number"],
            c["company_name"],
            c["state"],
            c.get("city"),
            c.get("address"),
            c.get("zip_code"),
            c.get("phone"),
            c.get("website"),
            c.get("employee_count"),
            c.get("annual_revenue"),
            psycopg2.extras.Json(c.get("insurance", {})),
            psycopg2.extras.Json(c.get("metadata", {})),
        )
        for c in carriers
    ]

    sql = """
        INSERT INTO carriers (
            duns_number, company_name, state, city, address, zip_code,
            phone, website, employee_count, annual_revenue, insurance, metadata
        ) VALUES %s
        ON CONFLICT (duns_number) DO UPDATE SET
            company_name   = EXCLUDED.company_name,
            state          = EXCLUDED.state,
            city           = EXCLUDED.city,
            address        = EXCLUDED.address,
            zip_code       = EXCLUDED.zip_code,
            phone          = EXCLUDED.phone,
            website        = EXCLUDED.website,
            employee_count = EXCLUDED.employee_count,
            annual_revenue = EXCLUDED.annual_revenue,
            insurance      = EXCLUDED.insurance,
            metadata       = EXCLUDED.metadata
        RETURNING *
    """
    with get_cursor(conn) as cur:
        psycopg2.extras.execute_values(cur, sql, rows, fetch=True)
        return [dict(row) for row in cur.fetchall()]


def search_carriers(
    conn: PgConnection,
    *,
    duns_number: str | None = None,
    company_name: str | None = None,
    state: str | None = None,
    city: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[dict[str, Any]]:
    """Return carriers matching the provided filter criteria.

    All filters are optional and ANDed together.
    Full-text search is used for company_name.
    """
    conditions: list[str] = []
    params: dict[str, Any] = {"limit": limit, "offset": offset}

    if duns_number:
        conditions.append("duns_number = %(duns_number)s")
        params["duns_number"] = duns_number

    if company_name:
        conditions.append(
            "to_tsvector('english', company_name) @@ plainto_tsquery('english', %(company_name)s)"
        )
        params["company_name"] = company_name

    if state:
        conditions.append("state = %(state)s")
        params["state"] = state.upper()

    if city:
        conditions.append("city ILIKE %(city)s")
        params["city"] = f"%{city}%"

    where_clause = ("WHERE " + " AND ".join(conditions)) if conditions else ""

    sql = f"""
        SELECT * FROM carriers
        {where_clause}
        ORDER BY company_name
        LIMIT %(limit)s OFFSET %(offset)s
    """
    with get_cursor(conn) as cur:
        cur.execute(sql, params)
        return [dict(row) for row in cur.fetchall()]


def get_carrier_by_id(conn: PgConnection, carrier_id: int) -> dict[str, Any] | None:
    with get_cursor(conn) as cur:
        cur.execute("SELECT * FROM carriers WHERE id = %s", (carrier_id,))
        row = cur.fetchone()
        return dict(row) if row else None


def get_carrier_by_duns(conn: PgConnection, duns_number: str) -> dict[str, Any] | None:
    with get_cursor(conn) as cur:
        cur.execute("SELECT * FROM carriers WHERE duns_number = %s", (duns_number,))
        row = cur.fetchone()
        return dict(row) if row else None


def update_insurance(
    conn: PgConnection, carrier_id: int, insurance: dict[str, Any]
) -> dict[str, Any] | None:
    """Replace the insurance JSONB field for a carrier. Returns updated row or None."""
    sql = """
        UPDATE carriers
        SET insurance = %(insurance)s::jsonb
        WHERE id = %(carrier_id)s
        RETURNING *
    """
    with get_cursor(conn) as cur:
        cur.execute(sql, {
            "insurance":  psycopg2.extras.Json(insurance),
            "carrier_id": carrier_id,
        })
        row = cur.fetchone()
        return dict(row) if row else None


def delete_carrier(conn: PgConnection, carrier_id: int) -> bool:
    """Delete a carrier by primary key. Returns True if a row was deleted."""
    with get_cursor(conn) as cur:
        cur.execute(
            "DELETE FROM carriers WHERE id = %s RETURNING id", (carrier_id,)
        )
        return cur.fetchone() is not None


def count_carriers(
    conn: PgConnection,
    *,
    state: str | None = None,
    company_name: str | None = None,
) -> int:
    conditions: list[str] = []
    params: dict[str, Any] = {}

    if state:
        conditions.append("state = %(state)s")
        params["state"] = state.upper()

    if company_name:
        conditions.append(
            "to_tsvector('english', company_name) @@ plainto_tsquery('english', %(company_name)s)"
        )
        params["company_name"] = company_name

    where_clause = ("WHERE " + " AND ".join(conditions)) if conditions else ""
    sql = f"SELECT COUNT(*) FROM carriers {where_clause}"

    with get_cursor(conn) as cur:
        cur.execute(sql, params)
        return cur.fetchone()["count"]
