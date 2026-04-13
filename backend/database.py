"""Full database layer for the Carriers Management System.

Handles carrier records sourced from the company census (4.4M records) with
JSONB metadata, indexed lookups by DUNS/state/name, plus complete support for
loads/shipments, drivers, equipment, contacts, documents, insurance policies,
rate quotes, invoices, users, and audit logging.

All connections use psycopg2 with RealDictCursor. Schema is idempotent and can
be applied at startup via init_schema().
"""

from __future__ import annotations

import json
import os
from contextlib import contextmanager
from datetime import datetime, date
from decimal import Decimal
from typing import Any, Generator

import psycopg2
import psycopg2.extras
import psycopg2.pool
from psycopg2.extensions import connection as PgConnection, cursor as PgCursor

# ---------------------------------------------------------------------------
# DDL — full schema
# ---------------------------------------------------------------------------

SCHEMA_SQL = """
-- ------------------------------------------------------------------ carriers
CREATE TABLE IF NOT EXISTS carriers (
    id              SERIAL PRIMARY KEY,
    duns_number     VARCHAR(9)   NOT NULL UNIQUE,
    company_name    TEXT         NOT NULL,
    state           CHAR(2)      NOT NULL,
    city            TEXT,
    address         TEXT,
    zip_code        VARCHAR(10),
    phone           VARCHAR(20),
    fax             VARCHAR(20),
    email           TEXT,
    website         TEXT,
    mc_number       VARCHAR(20),
    dot_number      VARCHAR(20),
    scac_code       VARCHAR(10),
    carrier_type    VARCHAR(50)  DEFAULT 'trucking',
    status          VARCHAR(20)  DEFAULT 'active',
    employee_count  INTEGER,
    annual_revenue  BIGINT,
    fleet_size      INTEGER,
    operating_since DATE,
    insurance       JSONB        NOT NULL DEFAULT '{}',
    metadata        JSONB        NOT NULL DEFAULT '{}',
    created_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_carriers_duns     ON carriers (duns_number);
CREATE INDEX IF NOT EXISTS idx_carriers_state    ON carriers (state);
CREATE INDEX IF NOT EXISTS idx_carriers_mc       ON carriers (mc_number) WHERE mc_number IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_carriers_dot      ON carriers (dot_number) WHERE dot_number IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_carriers_status   ON carriers (status);
CREATE INDEX IF NOT EXISTS idx_carriers_name_fts ON carriers USING gin (to_tsvector('english', company_name));
CREATE INDEX IF NOT EXISTS idx_carriers_ins_gin  ON carriers USING gin (insurance);
CREATE INDEX IF NOT EXISTS idx_carriers_meta_gin ON carriers USING gin (metadata);

-- ------------------------------------------------------------------ drivers
CREATE TABLE IF NOT EXISTS drivers (
    id              SERIAL PRIMARY KEY,
    carrier_id      INTEGER REFERENCES carriers(id) ON DELETE SET NULL,
    first_name      TEXT         NOT NULL,
    last_name       TEXT         NOT NULL,
    license_number  TEXT,
    license_state   CHAR(2),
    license_class   VARCHAR(5),
    license_expiry  DATE,
    dob             DATE,
    phone           VARCHAR(20),
    email           TEXT,
    address         TEXT,
    city            TEXT,
    state           CHAR(2),
    zip_code        VARCHAR(10),
    hire_date       DATE,
    termination_date DATE,
    status          VARCHAR(20)  DEFAULT 'active',
    endorsements    TEXT[],
    violations      JSONB        NOT NULL DEFAULT '[]',
    certifications  JSONB        NOT NULL DEFAULT '[]',
    metadata        JSONB        NOT NULL DEFAULT '{}',
    created_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_drivers_carrier   ON drivers (carrier_id);
CREATE INDEX IF NOT EXISTS idx_drivers_status    ON drivers (status);
CREATE INDEX IF NOT EXISTS idx_drivers_license   ON drivers (license_number) WHERE license_number IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_drivers_name_fts  ON drivers USING gin (
    to_tsvector('english', first_name || ' ' || last_name)
);

-- ------------------------------------------------------------------ equipment
CREATE TABLE IF NOT EXISTS equipment (
    id              SERIAL PRIMARY KEY,
    carrier_id      INTEGER REFERENCES carriers(id) ON DELETE SET NULL,
    unit_number     TEXT,
    equipment_type  VARCHAR(50)  NOT NULL,
    make            TEXT,
    model           TEXT,
    year            SMALLINT,
    vin             VARCHAR(20),
    plate_number    VARCHAR(20),
    plate_state     CHAR(2),
    gross_weight    INTEGER,
    payload_capacity INTEGER,
    length_ft       NUMERIC(6,2),
    status          VARCHAR(20)  DEFAULT 'active',
    last_inspection DATE,
    next_inspection DATE,
    insurance       JSONB        NOT NULL DEFAULT '{}',
    metadata        JSONB        NOT NULL DEFAULT '{}',
    created_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_equipment_carrier ON equipment (carrier_id);
CREATE INDEX IF NOT EXISTS idx_equipment_type    ON equipment (equipment_type);
CREATE INDEX IF NOT EXISTS idx_equipment_status  ON equipment (status);
CREATE INDEX IF NOT EXISTS idx_equipment_vin     ON equipment (vin) WHERE vin IS NOT NULL;

-- ------------------------------------------------------------------ contacts
CREATE TABLE IF NOT EXISTS contacts (
    id              SERIAL PRIMARY KEY,
    carrier_id      INTEGER REFERENCES carriers(id) ON DELETE CASCADE,
    contact_type    VARCHAR(30)  DEFAULT 'general',
    first_name      TEXT,
    last_name       TEXT,
    title           TEXT,
    phone           VARCHAR(20),
    mobile          VARCHAR(20),
    email           TEXT,
    fax             VARCHAR(20),
    is_primary      BOOLEAN      DEFAULT FALSE,
    notes           TEXT,
    metadata        JSONB        NOT NULL DEFAULT '{}',
    created_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_contacts_carrier  ON contacts (carrier_id);
CREATE INDEX IF NOT EXISTS idx_contacts_type     ON contacts (contact_type);
CREATE INDEX IF NOT EXISTS idx_contacts_primary  ON contacts (carrier_id, is_primary) WHERE is_primary = TRUE;

-- ------------------------------------------------------------------ loads
CREATE TABLE IF NOT EXISTS loads (
    id              SERIAL PRIMARY KEY,
    load_number     TEXT         NOT NULL UNIQUE,
    carrier_id      INTEGER REFERENCES carriers(id) ON DELETE SET NULL,
    driver_id       INTEGER REFERENCES drivers(id)  ON DELETE SET NULL,
    equipment_id    INTEGER REFERENCES equipment(id) ON DELETE SET NULL,
    load_type       VARCHAR(50),
    status          VARCHAR(30)  DEFAULT 'pending',
    origin_address  TEXT,
    origin_city     TEXT,
    origin_state    CHAR(2),
    origin_zip      VARCHAR(10),
    dest_address    TEXT,
    dest_city       TEXT,
    dest_state      CHAR(2),
    dest_zip        VARCHAR(10),
    pickup_date     TIMESTAMPTZ,
    delivery_date   TIMESTAMPTZ,
    actual_pickup   TIMESTAMPTZ,
    actual_delivery TIMESTAMPTZ,
    commodity       TEXT,
    weight_lbs      NUMERIC(10,2),
    pieces          INTEGER,
    pallets         INTEGER,
    hazmat          BOOLEAN      DEFAULT FALSE,
    temperature_req NUMERIC(6,2),
    agreed_rate     NUMERIC(12,2),
    fuel_surcharge  NUMERIC(12,2),
    detention_fee   NUMERIC(12,2),
    total_charge    NUMERIC(12,2),
    currency        CHAR(3)      DEFAULT 'USD',
    po_number       TEXT,
    bol_number      TEXT,
    notes           TEXT,
    documents       JSONB        NOT NULL DEFAULT '[]',
    metadata        JSONB        NOT NULL DEFAULT '{}',
    created_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_loads_carrier     ON loads (carrier_id);
CREATE INDEX IF NOT EXISTS idx_loads_driver      ON loads (driver_id);
CREATE INDEX IF NOT EXISTS idx_loads_status      ON loads (status);
CREATE INDEX IF NOT EXISTS idx_loads_pickup_date ON loads (pickup_date);
CREATE INDEX IF NOT EXISTS idx_loads_delivery    ON loads (delivery_date);
CREATE INDEX IF NOT EXISTS idx_loads_origin_state ON loads (origin_state);
CREATE INDEX IF NOT EXISTS idx_loads_dest_state  ON loads (dest_state);
CREATE INDEX IF NOT EXISTS idx_loads_load_number ON loads (load_number);

-- ------------------------------------------------------------------ insurance_policies
CREATE TABLE IF NOT EXISTS insurance_policies (
    id              SERIAL PRIMARY KEY,
    carrier_id      INTEGER REFERENCES carriers(id) ON DELETE CASCADE,
    policy_number   TEXT         NOT NULL,
    provider        TEXT         NOT NULL,
    coverage_type   VARCHAR(50)  NOT NULL,
    coverage_amount NUMERIC(15,2),
    deductible      NUMERIC(12,2),
    premium_annual  NUMERIC(12,2),
    effective_date  DATE,
    expiration_date DATE,
    active          BOOLEAN      DEFAULT TRUE,
    certificate_url TEXT,
    notes           TEXT,
    metadata        JSONB        NOT NULL DEFAULT '{}',
    created_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_insurance_carrier  ON insurance_policies (carrier_id);
CREATE INDEX IF NOT EXISTS idx_insurance_active   ON insurance_policies (carrier_id, active) WHERE active = TRUE;
CREATE INDEX IF NOT EXISTS idx_insurance_expiry   ON insurance_policies (expiration_date);
CREATE INDEX IF NOT EXISTS idx_insurance_type     ON insurance_policies (coverage_type);

-- ------------------------------------------------------------------ rate_quotes
CREATE TABLE IF NOT EXISTS rate_quotes (
    id              SERIAL PRIMARY KEY,
    carrier_id      INTEGER REFERENCES carriers(id) ON DELETE CASCADE,
    quote_number    TEXT         NOT NULL UNIQUE,
    load_type       VARCHAR(50),
    origin_state    CHAR(2),
    origin_zip      VARCHAR(10),
    dest_state      CHAR(2),
    dest_zip        VARCHAR(10),
    weight_min      NUMERIC(10,2),
    weight_max      NUMERIC(10,2),
    base_rate       NUMERIC(12,4),
    rate_per_mile   NUMERIC(10,4),
    rate_per_cwt    NUMERIC(10,4),
    fuel_surcharge_pct NUMERIC(6,4),
    valid_from      DATE,
    valid_until     DATE,
    status          VARCHAR(20)  DEFAULT 'active',
    notes           TEXT,
    metadata        JSONB        NOT NULL DEFAULT '{}',
    created_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_rates_carrier     ON rate_quotes (carrier_id);
CREATE INDEX IF NOT EXISTS idx_rates_origin      ON rate_quotes (origin_state, origin_zip);
CREATE INDEX IF NOT EXISTS idx_rates_dest        ON rate_quotes (dest_state, dest_zip);
CREATE INDEX IF NOT EXISTS idx_rates_valid       ON rate_quotes (valid_from, valid_until);
CREATE INDEX IF NOT EXISTS idx_rates_status      ON rate_quotes (status);

-- ------------------------------------------------------------------ invoices
CREATE TABLE IF NOT EXISTS invoices (
    id              SERIAL PRIMARY KEY,
    invoice_number  TEXT         NOT NULL UNIQUE,
    carrier_id      INTEGER REFERENCES carriers(id) ON DELETE SET NULL,
    load_id         INTEGER REFERENCES loads(id)    ON DELETE SET NULL,
    invoice_date    DATE         NOT NULL DEFAULT CURRENT_DATE,
    due_date        DATE,
    status          VARCHAR(20)  DEFAULT 'draft',
    subtotal        NUMERIC(12,2) NOT NULL DEFAULT 0,
    tax_amount      NUMERIC(12,2) NOT NULL DEFAULT 0,
    total_amount    NUMERIC(12,2) NOT NULL DEFAULT 0,
    paid_amount     NUMERIC(12,2) NOT NULL DEFAULT 0,
    currency        CHAR(3)       DEFAULT 'USD',
    payment_terms   TEXT,
    payment_method  VARCHAR(50),
    payment_date    DATE,
    notes           TEXT,
    line_items      JSONB        NOT NULL DEFAULT '[]',
    metadata        JSONB        NOT NULL DEFAULT '{}',
    created_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_invoices_carrier  ON invoices (carrier_id);
CREATE INDEX IF NOT EXISTS idx_invoices_load     ON invoices (load_id);
CREATE INDEX IF NOT EXISTS idx_invoices_status   ON invoices (status);
CREATE INDEX IF NOT EXISTS idx_invoices_date     ON invoices (invoice_date);
CREATE INDEX IF NOT EXISTS idx_invoices_due      ON invoices (due_date) WHERE status NOT IN ('paid', 'void');

-- ------------------------------------------------------------------ documents
CREATE TABLE IF NOT EXISTS documents (
    id              SERIAL PRIMARY KEY,
    carrier_id      INTEGER REFERENCES carriers(id) ON DELETE CASCADE,
    load_id         INTEGER REFERENCES loads(id)    ON DELETE SET NULL,
    driver_id       INTEGER REFERENCES drivers(id)  ON DELETE SET NULL,
    document_type   VARCHAR(50)  NOT NULL,
    document_name   TEXT         NOT NULL,
    file_url        TEXT,
    file_size       INTEGER,
    mime_type       VARCHAR(100),
    expiry_date     DATE,
    status          VARCHAR(20)  DEFAULT 'active',
    notes           TEXT,
    metadata        JSONB        NOT NULL DEFAULT '{}',
    created_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_documents_carrier ON documents (carrier_id);
CREATE INDEX IF NOT EXISTS idx_documents_load    ON documents (load_id);
CREATE INDEX IF NOT EXISTS idx_documents_driver  ON documents (driver_id);
CREATE INDEX IF NOT EXISTS idx_documents_type    ON documents (document_type);
CREATE INDEX IF NOT EXISTS idx_documents_expiry  ON documents (expiry_date) WHERE expiry_date IS NOT NULL;

-- ------------------------------------------------------------------ users
CREATE TABLE IF NOT EXISTS users (
    id              SERIAL PRIMARY KEY,
    username        TEXT         NOT NULL UNIQUE,
    email           TEXT         NOT NULL UNIQUE,
    password_hash   TEXT         NOT NULL,
    first_name      TEXT,
    last_name       TEXT,
    role            VARCHAR(30)  DEFAULT 'viewer',
    carrier_id      INTEGER REFERENCES carriers(id) ON DELETE SET NULL,
    is_active       BOOLEAN      DEFAULT TRUE,
    last_login      TIMESTAMPTZ,
    preferences     JSONB        NOT NULL DEFAULT '{}',
    created_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_users_email       ON users (email);
CREATE INDEX IF NOT EXISTS idx_users_carrier     ON users (carrier_id) WHERE carrier_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_users_role        ON users (role);

-- ------------------------------------------------------------------ audit_log
CREATE TABLE IF NOT EXISTS audit_log (
    id              BIGSERIAL PRIMARY KEY,
    user_id         INTEGER REFERENCES users(id) ON DELETE SET NULL,
    action          VARCHAR(50)  NOT NULL,
    table_name      TEXT         NOT NULL,
    record_id       INTEGER,
    old_values      JSONB,
    new_values      JSONB,
    ip_address      INET,
    user_agent      TEXT,
    created_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_audit_table       ON audit_log (table_name, record_id);
CREATE INDEX IF NOT EXISTS idx_audit_user        ON audit_log (user_id);
CREATE INDEX IF NOT EXISTS idx_audit_action      ON audit_log (action);
CREATE INDEX IF NOT EXISTS idx_audit_created     ON audit_log (created_at);

-- ------------------------------------------------------------------ triggers
CREATE OR REPLACE FUNCTION set_updated_at()
RETURNS TRIGGER LANGUAGE plpgsql AS $$
BEGIN
    NEW.updated_at = NOW();
    RETURN NEW;
END;
$$;

DO $$
DECLARE
    t TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY[
        'carriers', 'drivers', 'equipment', 'contacts', 'loads',
        'insurance_policies', 'rate_quotes', 'invoices', 'documents', 'users'
    ] LOOP
        EXECUTE format(
            'DROP TRIGGER IF EXISTS trg_%I_updated_at ON %I;
             CREATE TRIGGER trg_%I_updated_at
                 BEFORE UPDATE ON %I
                 FOR EACH ROW EXECUTE FUNCTION set_updated_at();',
            t, t, t, t
        );
    END LOOP;
END;
$$;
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
    """Open a single psycopg2 connection with RealDictCursor."""
    conn = psycopg2.connect(get_dsn(), cursor_factory=psycopg2.extras.RealDictCursor)
    conn.autocommit = False
    return conn


def create_pool(minconn: int = 2, maxconn: int = 10) -> psycopg2.pool.ThreadedConnectionPool:
    """Create a threaded connection pool."""
    return psycopg2.pool.ThreadedConnectionPool(
        minconn,
        maxconn,
        get_dsn(),
        cursor_factory=psycopg2.extras.RealDictCursor,
    )


@contextmanager
def get_cursor(conn: PgConnection) -> Generator[PgCursor, None, None]:
    """Yield a cursor, commit on success, rollback on exception."""
    cur = conn.cursor()
    try:
        yield cur
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        cur.close()


@contextmanager
def get_pool_cursor(
    pool: psycopg2.pool.ThreadedConnectionPool,
) -> Generator[PgCursor, None, None]:
    """Borrow a connection from pool, yield cursor, return connection on exit."""
    conn = pool.getconn()
    conn.autocommit = False
    try:
        with get_cursor(conn) as cur:
            yield cur
    finally:
        pool.putconn(conn)


# ---------------------------------------------------------------------------
# Schema initialisation
# ---------------------------------------------------------------------------

def init_schema(conn: PgConnection) -> None:
    """Create all tables, indexes, and triggers idempotently."""
    with get_cursor(conn) as cur:
        cur.execute(SCHEMA_SQL)


# ---------------------------------------------------------------------------
# Utility helpers
# ---------------------------------------------------------------------------

def _json(value: Any) -> psycopg2.extras.Json:
    return psycopg2.extras.Json(value)


def _row_or_none(cur: PgCursor) -> dict[str, Any] | None:
    row = cur.fetchone()
    return dict(row) if row else None


def _all_rows(cur: PgCursor) -> list[dict[str, Any]]:
    return [dict(row) for row in cur.fetchall()]


def _build_where(
    conditions: list[str],
    params: dict[str, Any],
) -> str:
    return ("WHERE " + " AND ".join(conditions)) if conditions else ""


# ---------------------------------------------------------------------------
# Carriers — CRUD
# ---------------------------------------------------------------------------

_CARRIER_INSERT_COLS = """
    duns_number, company_name, state, city, address, zip_code,
    phone, fax, email, website, mc_number, dot_number, scac_code,
    carrier_type, status, employee_count, annual_revenue,
    fleet_size, operating_since, insurance, metadata
"""

_CARRIER_INSERT_VALUES = """
    %(duns_number)s, %(company_name)s, %(state)s, %(city)s, %(address)s,
    %(zip_code)s, %(phone)s, %(fax)s, %(email)s, %(website)s,
    %(mc_number)s, %(dot_number)s, %(scac_code)s,
    %(carrier_type)s, %(status)s, %(employee_count)s, %(annual_revenue)s,
    %(fleet_size)s, %(operating_since)s,
    %(insurance)s::jsonb, %(metadata)s::jsonb
"""

_CARRIER_CONFLICT_UPDATE = """
    company_name   = EXCLUDED.company_name,
    state          = EXCLUDED.state,
    city           = EXCLUDED.city,
    address        = EXCLUDED.address,
    zip_code       = EXCLUDED.zip_code,
    phone          = EXCLUDED.phone,
    fax            = EXCLUDED.fax,
    email          = EXCLUDED.email,
    website        = EXCLUDED.website,
    mc_number      = EXCLUDED.mc_number,
    dot_number     = EXCLUDED.dot_number,
    scac_code      = EXCLUDED.scac_code,
    carrier_type   = EXCLUDED.carrier_type,
    status         = EXCLUDED.status,
    employee_count = EXCLUDED.employee_count,
    annual_revenue = EXCLUDED.annual_revenue,
    fleet_size     = EXCLUDED.fleet_size,
    operating_since = EXCLUDED.operating_since,
    insurance      = EXCLUDED.insurance,
    metadata       = EXCLUDED.metadata
"""


def _carrier_params(c: dict[str, Any]) -> dict[str, Any]:
    return {
        "duns_number":    c["duns_number"],
        "company_name":   c["company_name"],
        "state":          c["state"],
        "city":           c.get("city"),
        "address":        c.get("address"),
        "zip_code":       c.get("zip_code"),
        "phone":          c.get("phone"),
        "fax":            c.get("fax"),
        "email":          c.get("email"),
        "website":        c.get("website"),
        "mc_number":      c.get("mc_number"),
        "dot_number":     c.get("dot_number"),
        "scac_code":      c.get("scac_code"),
        "carrier_type":   c.get("carrier_type", "trucking"),
        "status":         c.get("status", "active"),
        "employee_count": c.get("employee_count"),
        "annual_revenue": c.get("annual_revenue"),
        "fleet_size":     c.get("fleet_size"),
        "operating_since": c.get("operating_since"),
        "insurance":      _json(c.get("insurance", {})),
        "metadata":       _json(c.get("metadata", {})),
    }


def upsert_carrier(conn: PgConnection, carrier: dict[str, Any]) -> dict[str, Any]:
    """Insert or update a single carrier keyed by duns_number. Returns the row."""
    sql = f"""
        INSERT INTO carriers ({_CARRIER_INSERT_COLS})
        VALUES ({_CARRIER_INSERT_VALUES})
        ON CONFLICT (duns_number) DO UPDATE SET
            {_CARRIER_CONFLICT_UPDATE}
        RETURNING *
    """
    with get_cursor(conn) as cur:
        cur.execute(sql, _carrier_params(carrier))
        return dict(cur.fetchone())


def bulk_upsert_carriers(
    conn: PgConnection,
    carriers: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Upsert a batch of carriers using execute_values. Returns all upserted rows."""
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
            c.get("fax"),
            c.get("email"),
            c.get("website"),
            c.get("mc_number"),
            c.get("dot_number"),
            c.get("scac_code"),
            c.get("carrier_type", "trucking"),
            c.get("status", "active"),
            c.get("employee_count"),
            c.get("annual_revenue"),
            c.get("fleet_size"),
            c.get("operating_since"),
            _json(c.get("insurance", {})),
            _json(c.get("metadata", {})),
        )
        for c in carriers
    ]

    sql = f"""
        INSERT INTO carriers ({_CARRIER_INSERT_COLS})
        VALUES %s
        ON CONFLICT (duns_number) DO UPDATE SET
            {_CARRIER_CONFLICT_UPDATE}
        RETURNING *
    """
    with get_cursor(conn) as cur:
        psycopg2.extras.execute_values(cur, sql, rows, fetch=True)
        return _all_rows(cur)


def get_carrier_by_id(conn: PgConnection, carrier_id: int) -> dict[str, Any] | None:
    with get_cursor(conn) as cur:
        cur.execute("SELECT * FROM carriers WHERE id = %s", (carrier_id,))
        return _row_or_none(cur)


def get_carrier_by_duns(conn: PgConnection, duns_number: str) -> dict[str, Any] | None:
    with get_cursor(conn) as cur:
        cur.execute("SELECT * FROM carriers WHERE duns_number = %s", (duns_number,))
        return _row_or_none(cur)


def get_carrier_by_mc(conn: PgConnection, mc_number: str) -> dict[str, Any] | None:
    with get_cursor(conn) as cur:
        cur.execute("SELECT * FROM carriers WHERE mc_number = %s", (mc_number,))
        return _row_or_none(cur)


def get_carrier_by_dot(conn: PgConnection, dot_number: str) -> dict[str, Any] | None:
    with get_cursor(conn) as cur:
        cur.execute("SELECT * FROM carriers WHERE dot_number = %s", (dot_number,))
        return _row_or_none(cur)


def search_carriers(
    conn: PgConnection,
    *,
    duns_number: str | None = None,
    company_name: str | None = None,
    state: str | None = None,
    city: str | None = None,
    mc_number: str | None = None,
    dot_number: str | None = None,
    carrier_type: str | None = None,
    status: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[dict[str, Any]]:
    """Return carriers matching all provided filters (ANDed)."""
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
    if mc_number:
        conditions.append("mc_number = %(mc_number)s")
        params["mc_number"] = mc_number
    if dot_number:
        conditions.append("dot_number = %(dot_number)s")
        params["dot_number"] = dot_number
    if carrier_type:
        conditions.append("carrier_type = %(carrier_type)s")
        params["carrier_type"] = carrier_type
    if status:
        conditions.append("status = %(status)s")
        params["status"] = status

    where = _build_where(conditions, params)
    sql = f"""
        SELECT * FROM carriers
        {where}
        ORDER BY company_name
        LIMIT %(limit)s OFFSET %(offset)s
    """
    with get_cursor(conn) as cur:
        cur.execute(sql, params)
        return _all_rows(cur)


def count_carriers(
    conn: PgConnection,
    *,
    state: str | None = None,
    company_name: str | None = None,
    status: str | None = None,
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
    if status:
        conditions.append("status = %(status)s")
        params["status"] = status

    where = _build_where(conditions, params)
    sql = f"SELECT COUNT(*) AS count FROM carriers {where}"
    with get_cursor(conn) as cur:
        cur.execute(sql, params)
        return cur.fetchone()["count"]


def update_carrier_status(
    conn: PgConnection,
    carrier_id: int,
    status: str,
) -> dict[str, Any] | None:
    sql = """
        UPDATE carriers SET status = %(status)s
        WHERE id = %(id)s
        RETURNING *
    """
    with get_cursor(conn) as cur:
        cur.execute(sql, {"status": status, "id": carrier_id})
        return _row_or_none(cur)


def update_carrier_fields(
    conn: PgConnection,
    carrier_id: int,
    fields: dict[str, Any],
) -> dict[str, Any] | None:
    """Patch specific columns on a carrier row. Only whitelisted columns accepted."""
    allowed = {
        "company_name", "city", "address", "zip_code", "phone", "fax",
        "email", "website", "mc_number", "dot_number", "scac_code",
        "carrier_type", "status", "employee_count", "annual_revenue",
        "fleet_size", "operating_since",
    }
    updates = {k: v for k, v in fields.items() if k in allowed}
    if not updates:
        return get_carrier_by_id(conn, carrier_id)

    set_clause = ", ".join(f"{col} = %({col})s" for col in updates)
    updates["id"] = carrier_id
    sql = f"UPDATE carriers SET {set_clause} WHERE id = %(id)s RETURNING *"
    with get_cursor(conn) as cur:
        cur.execute(sql, updates)
        return _row_or_none(cur)


def update_insurance(
    conn: PgConnection,
    carrier_id: int,
    insurance: dict[str, Any],
) -> dict[str, Any] | None:
    """Replace the insurance JSONB field on a carrier row."""
    sql = """
        UPDATE carriers
        SET insurance = %(insurance)s::jsonb
        WHERE id = %(id)s
        RETURNING *
    """
    with get_cursor(conn) as cur:
        cur.execute(sql, {"insurance": _json(insurance), "id": carrier_id})
        return _row_or_none(cur)


def merge_carrier_metadata(
    conn: PgConnection,
    carrier_id: int,
    metadata: dict[str, Any],
) -> dict[str, Any] | None:
    """Deep-merge new keys into the existing metadata JSONB without overwriting."""
    sql = """
        UPDATE carriers
        SET metadata = metadata || %(metadata)s::jsonb
        WHERE id = %(id)s
        RETURNING *
    """
    with get_cursor(conn) as cur:
        cur.execute(sql, {"metadata": _json(metadata), "id": carrier_id})
        return _row_or_none(cur)


def delete_carrier(conn: PgConnection, carrier_id: int) -> bool:
    with get_cursor(conn) as cur:
        cur.execute("DELETE FROM carriers WHERE id = %s RETURNING id", (carrier_id,))
        return cur.fetchone() is not None


# ---------------------------------------------------------------------------
# Drivers — CRUD
# ---------------------------------------------------------------------------

def create_driver(conn: PgConnection, driver: dict[str, Any]) -> dict[str, Any]:
    sql = """
        INSERT INTO drivers (
            carrier_id, first_name, last_name, license_number, license_state,
            license_class, license_expiry, dob, phone, email, address,
            city, state, zip_code, hire_date, status,
            endorsements, violations, certifications, metadata
        ) VALUES (
            %(carrier_id)s, %(first_name)s, %(last_name)s, %(license_number)s,
            %(license_state)s, %(license_class)s, %(license_expiry)s, %(dob)s,
            %(phone)s, %(email)s, %(address)s, %(city)s, %(state)s,
            %(zip_code)s, %(hire_date)s, %(status)s,
            %(endorsements)s, %(violations)s::jsonb, %(certifications)s::jsonb,
            %(metadata)s::jsonb
        )
        RETURNING *
    """
    params = {
        "carrier_id":      driver.get("carrier_id"),
        "first_name":      driver["first_name"],
        "last_name":       driver["last_name"],
        "license_number":  driver.get("license_number"),
        "license_state":   driver.get("license_state"),
        "license_class":   driver.get("license_class"),
        "license_expiry":  driver.get("license_expiry"),
        "dob":             driver.get("dob"),
        "phone":           driver.get("phone"),
        "email":           driver.get("email"),
        "address":         driver.get("address"),
        "city":            driver.get("city"),
        "state":           driver.get("state"),
        "zip_code":        driver.get("zip_code"),
        "hire_date":       driver.get("hire_date"),
        "status":          driver.get("status", "active"),
        "endorsements":    driver.get("endorsements", []),
        "violations":      _json(driver.get("violations", [])),
        "certifications":  _json(driver.get("certifications", [])),
        "metadata":        _json(driver.get("metadata", {})),
    }
    with get_cursor(conn) as cur:
        cur.execute(sql, params)
        return dict(cur.fetchone())


def get_driver_by_id(conn: PgConnection, driver_id: int) -> dict[str, Any] | None:
    with get_cursor(conn) as cur:
        cur.execute("SELECT * FROM drivers WHERE id = %s", (driver_id,))
        return _row_or_none(cur)


def get_drivers_for_carrier(
    conn: PgConnection,
    carrier_id: int,
    *,
    status: str | None = None,
) -> list[dict[str, Any]]:
    params: dict[str, Any] = {"carrier_id": carrier_id}
    extra = ""
    if status:
        extra = "AND status = %(status)s"
        params["status"] = status
    sql = f"""
        SELECT * FROM drivers
        WHERE carrier_id = %(carrier_id)s {extra}
        ORDER BY last_name, first_name
    """
    with get_cursor(conn) as cur:
        cur.execute(sql, params)
        return _all_rows(cur)


def search_drivers(
    conn: PgConnection,
    *,
    carrier_id: int | None = None,
    name: str | None = None,
    license_state: str | None = None,
    status: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[dict[str, Any]]:
    conditions: list[str] = []
    params: dict[str, Any] = {"limit": limit, "offset": offset}

    if carrier_id is not None:
        conditions.append("carrier_id = %(carrier_id)s")
        params["carrier_id"] = carrier_id
    if name:
        conditions.append(
            "to_tsvector('english', first_name || ' ' || last_name) "
            "@@ plainto_tsquery('english', %(name)s)"
        )
        params["name"] = name
    if license_state:
        conditions.append("license_state = %(license_state)s")
        params["license_state"] = license_state.upper()
    if status:
        conditions.append("status = %(status)s")
        params["status"] = status

    where = _build_where(conditions, params)
    sql = f"""
        SELECT d.*, c.company_name AS carrier_name
        FROM drivers d
        LEFT JOIN carriers c ON c.id = d.carrier_id
        {where}
        ORDER BY d.last_name, d.first_name
        LIMIT %(limit)s OFFSET %(offset)s
    """
    with get_cursor(conn) as cur:
        cur.execute(sql, params)
        return _all_rows(cur)


def update_driver(
    conn: PgConnection,
    driver_id: int,
    fields: dict[str, Any],
) -> dict[str, Any] | None:
    allowed = {
        "carrier_id", "first_name", "last_name", "license_number",
        "license_state", "license_class", "license_expiry", "phone",
        "email", "address", "city", "state", "zip_code",
        "hire_date", "termination_date", "status",
    }
    updates = {k: v for k, v in fields.items() if k in allowed}
    if not updates:
        return get_driver_by_id(conn, driver_id)

    set_clause = ", ".join(f"{col} = %({col})s" for col in updates)
    updates["id"] = driver_id
    sql = f"UPDATE drivers SET {set_clause} WHERE id = %(id)s RETURNING *"
    with get_cursor(conn) as cur:
        cur.execute(sql, updates)
        return _row_or_none(cur)


def delete_driver(conn: PgConnection, driver_id: int) -> bool:
    with get_cursor(conn) as cur:
        cur.execute("DELETE FROM drivers WHERE id = %s RETURNING id", (driver_id,))
        return cur.fetchone() is not None


def get_drivers_with_expiring_licenses(
    conn: PgConnection,
    days_ahead: int = 30,
) -> list[dict[str, Any]]:
    sql = """
        SELECT d.*, c.company_name AS carrier_name
        FROM drivers d
        LEFT JOIN carriers c ON c.id = d.carrier_id
        WHERE d.license_expiry BETWEEN CURRENT_DATE AND CURRENT_DATE + %(days)s
          AND d.status = 'active'
        ORDER BY d.license_expiry
    """
    with get_cursor(conn) as cur:
        cur.execute(sql, {"days": days_ahead})
        return _all_rows(cur)


# ---------------------------------------------------------------------------
# Equipment — CRUD
# ---------------------------------------------------------------------------

def create_equipment(conn: PgConnection, equip: dict[str, Any]) -> dict[str, Any]:
    sql = """
        INSERT INTO equipment (
            carrier_id, unit_number, equipment_type, make, model, year,
            vin, plate_number, plate_state, gross_weight, payload_capacity,
            length_ft, status, last_inspection, next_inspection,
            insurance, metadata
        ) VALUES (
            %(carrier_id)s, %(unit_number)s, %(equipment_type)s, %(make)s,
            %(model)s, %(year)s, %(vin)s, %(plate_number)s, %(plate_state)s,
            %(gross_weight)s, %(payload_capacity)s, %(length_ft)s, %(status)s,
            %(last_inspection)s, %(next_inspection)s,
            %(insurance)s::jsonb, %(metadata)s::jsonb
        )
        RETURNING *
    """
    params = {
        "carrier_id":       equip.get("carrier_id"),
        "unit_number":      equip.get("unit_number"),
        "equipment_type":   equip["equipment_type"],
        "make":             equip.get("make"),
        "model":            equip.get("model"),
        "year":             equip.get("year"),
        "vin":              equip.get("vin"),
        "plate_number":     equip.get("plate_number"),
        "plate_state":      equip.get("plate_state"),
        "gross_weight":     equip.get("gross_weight"),
        "payload_capacity": equip.get("payload_capacity"),
        "length_ft":        equip.get("length_ft"),
        "status":           equip.get("status", "active"),
        "last_inspection":  equip.get("last_inspection"),
        "next_inspection":  equip.get("next_inspection"),
        "insurance":        _json(equip.get("insurance", {})),
        "metadata":         _json(equip.get("metadata", {})),
    }
    with get_cursor(conn) as cur:
        cur.execute(sql, params)
        return dict(cur.fetchone())


def get_equipment_by_id(conn: PgConnection, equipment_id: int) -> dict[str, Any] | None:
    with get_cursor(conn) as cur:
        cur.execute("SELECT * FROM equipment WHERE id = %s", (equipment_id,))
        return _row_or_none(cur)


def get_equipment_for_carrier(
    conn: PgConnection,
    carrier_id: int,
    *,
    equipment_type: str | None = None,
    status: str | None = None,
) -> list[dict[str, Any]]:
    params: dict[str, Any] = {"carrier_id": carrier_id}
    conditions = ["carrier_id = %(carrier_id)s"]
    if equipment_type:
        conditions.append("equipment_type = %(equipment_type)s")
        params["equipment_type"] = equipment_type
    if status:
        conditions.append("status = %(status)s")
        params["status"] = status

    sql = f"""
        SELECT * FROM equipment
        WHERE {' AND '.join(conditions)}
        ORDER BY equipment_type, unit_number
    """
    with get_cursor(conn) as cur:
        cur.execute(sql, params)
        return _all_rows(cur)


def update_equipment(
    conn: PgConnection,
    equipment_id: int,
    fields: dict[str, Any],
) -> dict[str, Any] | None:
    allowed = {
        "carrier_id", "unit_number", "equipment_type", "make", "model",
        "year", "vin", "plate_number", "plate_state", "gross_weight",
        "payload_capacity", "length_ft", "status",
        "last_inspection", "next_inspection",
    }
    updates = {k: v for k, v in fields.items() if k in allowed}
    if not updates:
        return get_equipment_by_id(conn, equipment_id)

    set_clause = ", ".join(f"{col} = %({col})s" for col in updates)
    updates["id"] = equipment_id
    sql = f"UPDATE equipment SET {set_clause} WHERE id = %(id)s RETURNING *"
    with get_cursor(conn) as cur:
        cur.execute(sql, updates)
        return _row_or_none(cur)


def delete_equipment(conn: PgConnection, equipment_id: int) -> bool:
    with get_cursor(conn) as cur:
        cur.execute("DELETE FROM equipment WHERE id = %s RETURNING id", (equipment_id,))
        return cur.fetchone() is not None


def get_equipment_due_inspection(
    conn: PgConnection,
    days_ahead: int = 30,
) -> list[dict[str, Any]]:
    sql = """
        SELECT e.*, c.company_name AS carrier_name
        FROM equipment e
        LEFT JOIN carriers c ON c.id = e.carrier_id
        WHERE e.next_inspection BETWEEN CURRENT_DATE AND CURRENT_DATE + %(days)s
          AND e.status = 'active'
        ORDER BY e.next_inspection
    """
    with get_cursor(conn) as cur:
        cur.execute(sql, {"days": days_ahead})
        return _all_rows(cur)


# ---------------------------------------------------------------------------
# Contacts — CRUD
# ---------------------------------------------------------------------------

def create_contact(conn: PgConnection, contact: dict[str, Any]) -> dict[str, Any]:
    sql = """
        INSERT INTO contacts (
            carrier_id, contact_type, first_name, last_name, title,
            phone, mobile, email, fax, is_primary, notes, metadata
        ) VALUES (
            %(carrier_id)s, %(contact_type)s, %(first_name)s, %(last_name)s,
            %(title)s, %(phone)s, %(mobile)s, %(email)s, %(fax)s,
            %(is_primary)s, %(notes)s, %(metadata)s::jsonb
        )
        RETURNING *
    """
    params = {
        "carrier_id":   contact["carrier_id"],
        "contact_type": contact.get("contact_type", "general"),
        "first_name":   contact.get("first_name"),
        "last_name":    contact.get("last_name"),
        "title":        contact.get("title"),
        "phone":        contact.get("phone"),
        "mobile":       contact.get("mobile"),
        "email":        contact.get("email"),
        "fax":          contact.get("fax"),
        "is_primary":   contact.get("is_primary", False),
        "notes":        contact.get("notes"),
        "metadata":     _json(contact.get("metadata", {})),
    }
    with get_cursor(conn) as cur:
        cur.execute(sql, params)
        return dict(cur.fetchone())


def get_contacts_for_carrier(
    conn: PgConnection,
    carrier_id: int,
    *,
    contact_type: str | None = None,
) -> list[dict[str, Any]]:
    params: dict[str, Any] = {"carrier_id": carrier_id}
    extra = ""
    if contact_type:
        extra = "AND contact_type = %(contact_type)s"
        params["contact_type"] = contact_type
    sql = f"""
        SELECT * FROM contacts
        WHERE carrier_id = %(carrier_id)s {extra}
        ORDER BY is_primary DESC, last_name, first_name
    """
    with get_cursor(conn) as cur:
        cur.execute(sql, params)
        return _all_rows(cur)


def delete_contact(conn: PgConnection, contact_id: int) -> bool:
    with get_cursor(conn) as cur:
        cur.execute("DELETE FROM contacts WHERE id = %s RETURNING id", (contact_id,))
        return cur.fetchone() is not None


# ---------------------------------------------------------------------------
# Loads — CRUD
# ---------------------------------------------------------------------------

def create_load(conn: PgConnection, load: dict[str, Any]) -> dict[str, Any]:
    sql = """
        INSERT INTO loads (
            load_number, carrier_id, driver_id, equipment_id, load_type,
            status, origin_address, origin_city, origin_state, origin_zip,
            dest_address, dest_city, dest_state, dest_zip,
            pickup_date, delivery_date, commodity, weight_lbs, pieces,
            pallets, hazmat, temperature_req, agreed_rate, fuel_surcharge,
            detention_fee, total_charge, currency, po_number, bol_number,
            notes, documents, metadata
        ) VALUES (
            %(load_number)s, %(carrier_id)s, %(driver_id)s, %(equipment_id)s,
            %(load_type)s, %(status)s,
            %(origin_address)s, %(origin_city)s, %(origin_state)s, %(origin_zip)s,
            %(dest_address)s, %(dest_city)s, %(dest_state)s, %(dest_zip)s,
            %(pickup_date)s, %(delivery_date)s, %(commodity)s, %(weight_lbs)s,
            %(pieces)s, %(pallets)s, %(hazmat)s, %(temperature_req)s,
            %(agreed_rate)s, %(fuel_surcharge)s, %(detention_fee)s,
            %(total_charge)s, %(currency)s, %(po_number)s, %(bol_number)s,
            %(notes)s, %(documents)s::jsonb, %(metadata)s::jsonb
        )
        RETURNING *
    """
    params = {
        "load_number":     load["load_number"],
        "carrier_id":      load.get("carrier_id"),
        "driver_id":       load.get("driver_id"),
        "equipment_id":    load.get("equipment_id"),
        "load_type":       load.get("load_type"),
        "status":          load.get("status", "pending"),
        "origin_address":  load.get("origin_address"),
        "origin_city":     load.get("origin_city"),
        "origin_state":    load.get("origin_state"),
        "origin_zip":      load.get("origin_zip"),
        "dest_address":    load.get("dest_address"),
        "dest_city":       load.get("dest_city"),
        "dest_state":      load.get("dest_state"),
        "dest_zip":        load.get("dest_zip"),
        "pickup_date":     load.get("pickup_date"),
        "delivery_date":   load.get("delivery_date"),
        "commodity":       load.get("commodity"),
        "weight_lbs":      load.get("weight_lbs"),
        "pieces":          load.get("pieces"),
        "pallets":         load.get("pallets"),
        "hazmat":          load.get("hazmat", False),
        "temperature_req": load.get("temperature_req"),
        "agreed_rate":     load.get("agreed_rate"),
        "fuel_surcharge":  load.get("fuel_surcharge"),
        "detention_fee":   load.get("detention_fee"),
        "total_charge":    load.get("total_charge"),
        "currency":        load.get("currency", "USD"),
        "po_number":       load.get("po_number"),
        "bol_number":      load.get("bol_number"),
        "notes":           load.get("notes"),
        "documents":       _json(load.get("documents", [])),
        "metadata":        _json(load.get("metadata", {})),
    }
    with get_cursor(conn) as cur:
        cur.execute(sql, params)
        return dict(cur.fetchone())


def get_load_by_id(conn: PgConnection, load_id: int) -> dict[str, Any] | None:
    sql = """
        SELECT l.*,
               c.company_name AS carrier_name,
               d.first_name || ' ' || d.last_name AS driver_name,
               e.unit_number AS equipment_unit
        FROM loads l
        LEFT JOIN carriers  c ON c.id = l.carrier_id
        LEFT JOIN drivers   d ON d.id = l.driver_id
        LEFT JOIN equipment e ON e.id = l.equipment_id
        WHERE l.id = %s
    """
    with get_cursor(conn) as cur:
        cur.execute(sql, (load_id,))
        return _row_or_none(cur)


def get_load_by_number(conn: PgConnection, load_number: str) -> dict[str, Any] | None:
    with get_cursor(conn) as cur:
        cur.execute("SELECT * FROM loads WHERE load_number = %s", (load_number,))
        return _row_or_none(cur)


def search_loads(
    conn: PgConnection,
    *,
    carrier_id: int | None = None,
    driver_id: int | None = None,
    status: str | None = None,
    origin_state: str | None = None,
    dest_state: str | None = None,
    pickup_from: str | None = None,
    pickup_to: str | None = None,
    hazmat: bool | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[dict[str, Any]]:
    conditions: list[str] = []
    params: dict[str, Any] = {"limit": limit, "offset": offset}

    if carrier_id is not None:
        conditions.append("l.carrier_id = %(carrier_id)s")
        params["carrier_id"] = carrier_id
    if driver_id is not None:
        conditions.append("l.driver_id = %(driver_id)s")
        params["driver_id"] = driver_id
    if status:
        conditions.append("l.status = %(status)s")
        params["status"] = status
    if origin_state:
        conditions.append("l.origin_state = %(origin_state)s")
        params["origin_state"] = origin_state.upper()
    if dest_state:
        conditions.append("l.dest_state = %(dest_state)s")
        params["dest_state"] = dest_state.upper()
    if pickup_from:
        conditions.append("l.pickup_date >= %(pickup_from)s")
        params["pickup_from"] = pickup_from
    if pickup_to:
        conditions.append("l.pickup_date <= %(pickup_to)s")
        params["pickup_to"] = pickup_to
    if hazmat is not None:
        conditions.append("l.hazmat = %(hazmat)s")
        params["hazmat"] = hazmat

    where = _build_where(conditions, params)
    sql = f"""
        SELECT l.*,
               c.company_name AS carrier_name,
               d.first_name || ' ' || d.last_name AS driver_name
        FROM loads l
        LEFT JOIN carriers c ON c.id = l.carrier_id
        LEFT JOIN drivers  d ON d.id = l.driver_id
        {where}
        ORDER BY l.pickup_date DESC
        LIMIT %(limit)s OFFSET %(offset)s
    """
    with get_cursor(conn) as cur:
        cur.execute(sql, params)
        return _all_rows(cur)


def update_load_status(
    conn: PgConnection,
    load_id: int,
    status: str,
    *,
    actual_pickup: str | None = None,
    actual_delivery: str | None = None,
) -> dict[str, Any] | None:
    extra_sets = ""
    params: dict[str, Any] = {"status": status, "id": load_id}
    if actual_pickup:
        extra_sets += ", actual_pickup = %(actual_pickup)s"
        params["actual_pickup"] = actual_pickup
    if actual_delivery:
        extra_sets += ", actual_delivery = %(actual_delivery)s"
        params["actual_delivery"] = actual_delivery

    sql = f"""
        UPDATE loads
        SET status = %(status)s {extra_sets}
        WHERE id = %(id)s
        RETURNING *
    """
    with get_cursor(conn) as cur:
        cur.execute(sql, params)
        return _row_or_none(cur)


def assign_load_carrier(
    conn: PgConnection,
    load_id: int,
    carrier_id: int,
    driver_id: int | None = None,
    equipment_id: int | None = None,
) -> dict[str, Any] | None:
    sql = """
        UPDATE loads
        SET carrier_id = %(carrier_id)s,
            driver_id  = %(driver_id)s,
            equipment_id = %(equipment_id)s,
            status = CASE WHEN status = 'pending' THEN 'assigned' ELSE status END
        WHERE id = %(id)s
        RETURNING *
    """
    with get_cursor(conn) as cur:
        cur.execute(sql, {
            "carrier_id":   carrier_id,
            "driver_id":    driver_id,
            "equipment_id": equipment_id,
            "id":           load_id,
        })
        return _row_or_none(cur)


def delete_load(conn: PgConnection, load_id: int) -> bool:
    with get_cursor(conn) as cur:
        cur.execute("DELETE FROM loads WHERE id = %s RETURNING id", (load_id,))
        return cur.fetchone() is not None


# ---------------------------------------------------------------------------
# Insurance Policies — CRUD
# ---------------------------------------------------------------------------

def create_insurance_policy(
    conn: PgConnection,
    policy: dict[str, Any],
) -> dict[str, Any]:
    sql = """
        INSERT INTO insurance_policies (
            carrier_id, policy_number, provider, coverage_type,
            coverage_amount, deductible, premium_annual,
            effective_date, expiration_date, active,
            certificate_url, notes, metadata
        ) VALUES (
            %(carrier_id)s, %(policy_number)s, %(provider)s, %(coverage_type)s,
            %(coverage_amount)s, %(deductible)s, %(premium_annual)s,
            %(effective_date)s, %(expiration_date)s, %(active)s,
            %(certificate_url)s, %(notes)s, %(metadata)s::jsonb
        )
        RETURNING *
    """
    params = {
        "carrier_id":      policy["carrier_id"],
        "policy_number":   policy["policy_number"],
        "provider":        policy["provider"],
        "coverage_type":   policy["coverage_type"],
        "coverage_amount": policy.get("coverage_amount"),
        "deductible":      policy.get("deductible"),
        "premium_annual":  policy.get("premium_annual"),
        "effective_date":  policy.get("effective_date"),
        "expiration_date": policy.get("expiration_date"),
        "active":          policy.get("active", True),
        "certificate_url": policy.get("certificate_url"),
        "notes":           policy.get("notes"),
        "metadata":        _json(policy.get("metadata", {})),
    }
    with get_cursor(conn) as cur:
        cur.execute(sql, params)
        return dict(cur.fetchone())


def get_insurance_policies(
    conn: PgConnection,
    carrier_id: int,
    *,
    active_only: bool = False,
) -> list[dict[str, Any]]:
    params: dict[str, Any] = {"carrier_id": carrier_id}
    extra = "AND active = TRUE" if active_only else ""
    sql = f"""
        SELECT * FROM insurance_policies
        WHERE carrier_id = %(carrier_id)s {extra}
        ORDER BY coverage_type, expiration_date
    """
    with get_cursor(conn) as cur:
        cur.execute(sql, params)
        return _all_rows(cur)


def get_expiring_policies(
    conn: PgConnection,
    days_ahead: int = 60,
) -> list[dict[str, Any]]:
    sql = """
        SELECT ip.*, c.company_name AS carrier_name
        FROM insurance_policies ip
        JOIN carriers c ON c.id = ip.carrier_id
        WHERE ip.expiration_date BETWEEN CURRENT_DATE AND CURRENT_DATE + %(days)s
          AND ip.active = TRUE
        ORDER BY ip.expiration_date
    """
    with get_cursor(conn) as cur:
        cur.execute(sql, {"days": days_ahead})
        return _all_rows(cur)


def update_insurance_policy(
    conn: PgConnection,
    policy_id: int,
    fields: dict[str, Any],
) -> dict[str, Any] | None:
    allowed = {
        "policy_number", "provider", "coverage_type", "coverage_amount",
        "deductible", "premium_annual", "effective_date", "expiration_date",
        "active", "certificate_url", "notes",
    }
    updates = {k: v for k, v in fields.items() if k in allowed}
    if not updates:
        with get_cursor(conn) as cur:
            cur.execute("SELECT * FROM insurance_policies WHERE id = %s", (policy_id,))
            return _row_or_none(cur)

    set_clause = ", ".join(f"{col} = %({col})s" for col in updates)
    updates["id"] = policy_id
    sql = f"UPDATE insurance_policies SET {set_clause} WHERE id = %(id)s RETURNING *"
    with get_cursor(conn) as cur:
        cur.execute(sql, updates)
        return _row_or_none(cur)


def delete_insurance_policy(conn: PgConnection, policy_id: int) -> bool:
    with get_cursor(conn) as cur:
        cur.execute(
            "DELETE FROM insurance_policies WHERE id = %s RETURNING id", (policy_id,)
        )
        return cur.fetchone() is not None


# ---------------------------------------------------------------------------
# Rate Quotes — CRUD
# ---------------------------------------------------------------------------

def create_rate_quote(conn: PgConnection, rate: dict[str, Any]) -> dict[str, Any]:
    sql = """
        INSERT INTO rate_quotes (
            carrier_id, quote_number, load_type,
            origin_state, origin_zip, dest_state, dest_zip,
            weight_min, weight_max, base_rate, rate_per_mile,
            rate_per_cwt, fuel_surcharge_pct,
            valid_from, valid_until, status, notes, metadata
        ) VALUES (
            %(carrier_id)s, %(quote_number)s, %(load_type)s,
            %(origin_state)s, %(origin_zip)s, %(dest_state)s, %(dest_zip)s,
            %(weight_min)s, %(weight_max)s, %(base_rate)s, %(rate_per_mile)s,
            %(rate_per_cwt)s, %(fuel_surcharge_pct)s,
            %(valid_from)s, %(valid_until)s, %(status)s, %(notes)s,
            %(metadata)s::jsonb
        )
        RETURNING *
    """
    params = {
        "carrier_id":         rate["carrier_id"],
        "quote_number":       rate["quote_number"],
        "load_type":          rate.get("load_type"),
        "origin_state":       rate.get("origin_state"),
        "origin_zip":         rate.get("origin_zip"),
        "dest_state":         rate.get("dest_state"),
        "dest_zip":           rate.get("dest_zip"),
        "weight_min":         rate.get("weight_min"),
        "weight_max":         rate.get("weight_max"),
        "base_rate":          rate.get("base_rate"),
        "rate_per_mile":      rate.get("rate_per_mile"),
        "rate_per_cwt":       rate.get("rate_per_cwt"),
        "fuel_surcharge_pct": rate.get("fuel_surcharge_pct"),
        "valid_from":         rate.get("valid_from"),
        "valid_until":        rate.get("valid_until"),
        "status":             rate.get("status", "active"),
        "notes":              rate.get("notes"),
        "metadata":           _json(rate.get("metadata", {})),
    }
    with get_cursor(conn) as cur:
        cur.execute(sql, params)
        return dict(cur.fetchone())


def get_rates_for_carrier(
    conn: PgConnection,
    carrier_id: int,
    *,
    active_only: bool = True,
) -> list[dict[str, Any]]:
    params: dict[str, Any] = {"carrier_id": carrier_id}
    extra = "AND status = 'active' AND valid_until >= CURRENT_DATE" if active_only else ""
    sql = f"""
        SELECT * FROM rate_quotes
        WHERE carrier_id = %(carrier_id)s {extra}
        ORDER BY origin_state, dest_state
    """
    with get_cursor(conn) as cur:
        cur.execute(sql, params)
        return _all_rows(cur)


def find_rates(
    conn: PgConnection,
    origin_state: str,
    dest_state: str,
    *,
    origin_zip: str | None = None,
    dest_zip: str | None = None,
    weight_lbs: float | None = None,
) -> list[dict[str, Any]]:
    conditions = [
        "rq.origin_state = %(origin_state)s",
        "rq.dest_state = %(dest_state)s",
        "rq.status = 'active'",
        "rq.valid_until >= CURRENT_DATE",
    ]
    params: dict[str, Any] = {
        "origin_state": origin_state.upper(),
        "dest_state": dest_state.upper(),
    }
    if weight_lbs is not None:
        conditions.append(
            "(rq.weight_min IS NULL OR rq.weight_min <= %(weight)s) AND "
            "(rq.weight_max IS NULL OR rq.weight_max >= %(weight)s)"
        )
        params["weight"] = weight_lbs

    sql = f"""
        SELECT rq.*, c.company_name AS carrier_name, c.mc_number, c.dot_number
        FROM rate_quotes rq
        JOIN carriers c ON c.id = rq.carrier_id
        WHERE {' AND '.join(conditions)}
        ORDER BY rq.base_rate NULLS LAST
    """
    with get_cursor(conn) as cur:
        cur.execute(sql, params)
        return _all_rows(cur)


def delete_rate_quote(conn: PgConnection, rate_id: int) -> bool:
    with get_cursor(conn) as cur:
        cur.execute("DELETE FROM rate_quotes WHERE id = %s RETURNING id", (rate_id,))
        return cur.fetchone() is not None


# ---------------------------------------------------------------------------
# Invoices — CRUD
# ---------------------------------------------------------------------------

def create_invoice(conn: PgConnection, invoice: dict[str, Any]) -> dict[str, Any]:
    sql = """
        INSERT INTO invoices (
            invoice_number, carrier_id, load_id, invoice_date, due_date,
            status, subtotal, tax_amount, total_amount, paid_amount,
            currency, payment_terms, notes, line_items, metadata
        ) VALUES (
            %(invoice_number)s, %(carrier_id)s, %(load_id)s,
            %(invoice_date)s, %(due_date)s, %(status)s,
            %(subtotal)s, %(tax_amount)s, %(total_amount)s, %(paid_amount)s,
            %(currency)s, %(payment_terms)s, %(notes)s,
            %(line_items)s::jsonb, %(metadata)s::jsonb
        )
        RETURNING *
    """
    params = {
        "invoice_number": invoice["invoice_number"],
        "carrier_id":     invoice.get("carrier_id"),
        "load_id":        invoice.get("load_id"),
        "invoice_date":   invoice.get("invoice_date"),
        "due_date":       invoice.get("due_date"),
        "status":         invoice.get("status", "draft"),
        "subtotal":       invoice.get("subtotal", 0),
        "tax_amount":     invoice.get("tax_amount", 0),
        "total_amount":   invoice.get("total_amount", 0),
        "paid_amount":    invoice.get("paid_amount", 0),
        "currency":       invoice.get("currency", "USD"),
        "payment_terms":  invoice.get("payment_terms"),
        "notes":          invoice.get("notes"),
        "line_items":     _json(invoice.get("line_items", [])),
        "metadata":       _json(invoice.get("metadata", {})),
    }
    with get_cursor(conn) as cur:
        cur.execute(sql, params)
        return dict(cur.fetchone())


def get_invoice_by_id(conn: PgConnection, invoice_id: int) -> dict[str, Any] | None:
    with get_cursor(conn) as cur:
        cur.execute("SELECT * FROM invoices WHERE id = %s", (invoice_id,))
        return _row_or_none(cur)


def get_invoices_for_carrier(
    conn: PgConnection,
    carrier_id: int,
    *,
    status: str | None = None,
    limit: int = 100,
    offset: int = 0,
) -> list[dict[str, Any]]:
    params: dict[str, Any] = {"carrier_id": carrier_id, "limit": limit, "offset": offset}
    extra = "AND status = %(status)s" if status else ""
    if status:
        params["status"] = status
    sql = f"""
        SELECT * FROM invoices
        WHERE carrier_id = %(carrier_id)s {extra}
        ORDER BY invoice_date DESC
        LIMIT %(limit)s OFFSET %(offset)s
    """
    with get_cursor(conn) as cur:
        cur.execute(sql, params)
        return _all_rows(cur)


def mark_invoice_paid(
    conn: PgConnection,
    invoice_id: int,
    payment_date: str,
    payment_method: str | None = None,
) -> dict[str, Any] | None:
    sql = """
        UPDATE invoices
        SET status = 'paid',
            paid_amount = total_amount,
            payment_date = %(payment_date)s,
            payment_method = COALESCE(%(payment_method)s, payment_method)
        WHERE id = %(id)s
        RETURNING *
    """
    with get_cursor(conn) as cur:
        cur.execute(sql, {
            "payment_date":   payment_date,
            "payment_method": payment_method,
            "id":             invoice_id,
        })
        return _row_or_none(cur)


def get_overdue_invoices(conn: PgConnection) -> list[dict[str, Any]]:
    sql = """
        SELECT i.*, c.company_name AS carrier_name
        FROM invoices i
        JOIN carriers c ON c.id = i.carrier_id
        WHERE i.due_date < CURRENT_DATE
          AND i.status NOT IN ('paid', 'void')
        ORDER BY i.due_date
    """
    with get_cursor(conn) as cur:
        cur.execute(sql)
        return _all_rows(cur)


def delete_invoice(conn: PgConnection, invoice_id: int) -> bool:
    with get_cursor(conn) as cur:
        cur.execute("DELETE FROM invoices WHERE id = %s RETURNING id", (invoice_id,))
        return cur.fetchone() is not None


# ---------------------------------------------------------------------------
# Documents — CRUD
# ---------------------------------------------------------------------------

def create_document(conn: PgConnection, doc: dict[str, Any]) -> dict[str, Any]:
    sql = """
        INSERT INTO documents (
            carrier_id, load_id, driver_id, document_type, document_name,
            file_url, file_size, mime_type, expiry_date, status, notes, metadata
        ) VALUES (
            %(carrier_id)s, %(load_id)s, %(driver_id)s, %(document_type)s,
            %(document_name)s, %(file_url)s, %(file_size)s, %(mime_type)s,
            %(expiry_date)s, %(status)s, %(notes)s, %(metadata)s::jsonb
        )
        RETURNING *
    """
    params = {
        "carrier_id":    doc["carrier_id"],
        "load_id":       doc.get("load_id"),
        "driver_id":     doc.get("driver_id"),
        "document_type": doc["document_type"],
        "document_name": doc["document_name"],
        "file_url":      doc.get("file_url"),
        "file_size":     doc.get("file_size"),
        "mime_type":     doc.get("mime_type"),
        "expiry_date":   doc.get("expiry_date"),
        "status":        doc.get("status", "active"),
        "notes":         doc.get("notes"),
        "metadata":      _json(doc.get("metadata", {})),
    }
    with get_cursor(conn) as cur:
        cur.execute(sql, params)
        return dict(cur.fetchone())


def get_documents_for_carrier(
    conn: PgConnection,
    carrier_id: int,
    *,
    document_type: str | None = None,
) -> list[dict[str, Any]]:
    params: dict[str, Any] = {"carrier_id": carrier_id}
    extra = ""
    if document_type:
        extra = "AND document_type = %(document_type)s"
        params["document_type"] = document_type
    sql = f"""
        SELECT * FROM documents
        WHERE carrier_id = %(carrier_id)s {extra}
        ORDER BY document_type, document_name
    """
    with get_cursor(conn) as cur:
        cur.execute(sql, params)
        return _all_rows(cur)


def get_expiring_documents(
    conn: PgConnection,
    days_ahead: int = 30,
) -> list[dict[str, Any]]:
    sql = """
        SELECT d.*, c.company_name AS carrier_name
        FROM documents d
        JOIN carriers c ON c.id = d.carrier_id
        WHERE d.expiry_date BETWEEN CURRENT_DATE AND CURRENT_DATE + %(days)s
          AND d.status = 'active'
        ORDER BY d.expiry_date
    """
    with get_cursor(conn) as cur:
        cur.execute(sql, {"days": days_ahead})
        return _all_rows(cur)


def delete_document(conn: PgConnection, document_id: int) -> bool:
    with get_cursor(conn) as cur:
        cur.execute("DELETE FROM documents WHERE id = %s RETURNING id", (document_id,))
        return cur.fetchone() is not None


# ---------------------------------------------------------------------------
# Users — CRUD
# ---------------------------------------------------------------------------

def create_user(conn: PgConnection, user: dict[str, Any]) -> dict[str, Any]:
    sql = """
        INSERT INTO users (
            username, email, password_hash, first_name, last_name,
            role, carrier_id, is_active, preferences
        ) VALUES (
            %(username)s, %(email)s, %(password_hash)s, %(first_name)s,
            %(last_name)s, %(role)s, %(carrier_id)s, %(is_active)s,
            %(preferences)s::jsonb
        )
        RETURNING *
    """
    params = {
        "username":      user["username"],
        "email":         user["email"],
        "password_hash": user["password_hash"],
        "first_name":    user.get("first_name"),
        "last_name":     user.get("last_name"),
        "role":          user.get("role", "viewer"),
        "carrier_id":    user.get("carrier_id"),
        "is_active":     user.get("is_active", True),
        "preferences":   _json(user.get("preferences", {})),
    }
    with get_cursor(conn) as cur:
        cur.execute(sql, params)
        return dict(cur.fetchone())


def get_user_by_id(conn: PgConnection, user_id: int) -> dict[str, Any] | None:
    with get_cursor(conn) as cur:
        cur.execute("SELECT * FROM users WHERE id = %s", (user_id,))
        return _row_or_none(cur)


def get_user_by_email(conn: PgConnection, email: str) -> dict[str, Any] | None:
    with get_cursor(conn) as cur:
        cur.execute("SELECT * FROM users WHERE email = %s", (email,))
        return _row_or_none(cur)


def get_user_by_username(conn: PgConnection, username: str) -> dict[str, Any] | None:
    with get_cursor(conn) as cur:
        cur.execute("SELECT * FROM users WHERE username = %s", (username,))
        return _row_or_none(cur)


def update_user_last_login(conn: PgConnection, user_id: int) -> None:
    with get_cursor(conn) as cur:
        cur.execute(
            "UPDATE users SET last_login = NOW() WHERE id = %s",
            (user_id,),
        )


def update_user_role(
    conn: PgConnection,
    user_id: int,
    role: str,
) -> dict[str, Any] | None:
    with get_cursor(conn) as cur:
        cur.execute(
            "UPDATE users SET role = %s WHERE id = %s RETURNING *",
            (role, user_id),
        )
        return _row_or_none(cur)


def deactivate_user(conn: PgConnection, user_id: int) -> bool:
    with get_cursor(conn) as cur:
        cur.execute(
            "UPDATE users SET is_active = FALSE WHERE id = %s RETURNING id",
            (user_id,),
        )
        return cur.fetchone() is not None


def list_users(
    conn: PgConnection,
    *,
    role: str | None = None,
    carrier_id: int | None = None,
    active_only: bool = True,
) -> list[dict[str, Any]]:
    conditions: list[str] = []
    params: dict[str, Any] = {}

    if active_only:
        conditions.append("is_active = TRUE")
    if role:
        conditions.append("role = %(role)s")
        params["role"] = role
    if carrier_id is not None:
        conditions.append("carrier_id = %(carrier_id)s")
        params["carrier_id"] = carrier_id

    where = _build_where(conditions, params)
    sql = f"""
        SELECT id, username, email, first_name, last_name, role,
               carrier_id, is_active, last_login, created_at
        FROM users
        {where}
        ORDER BY last_name, first_name
    """
    with get_cursor(conn) as cur:
        cur.execute(sql, params)
        return _all_rows(cur)


# ---------------------------------------------------------------------------
# Audit Log — write & query
# ---------------------------------------------------------------------------

def log_action(
    conn: PgConnection,
    *,
    action: str,
    table_name: str,
    record_id: int | None = None,
    user_id: int | None = None,
    old_values: dict[str, Any] | None = None,
    new_values: dict[str, Any] | None = None,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> int:
    """Append an audit entry and return the new row id."""
    sql = """
        INSERT INTO audit_log (
            user_id, action, table_name, record_id,
            old_values, new_values, ip_address, user_agent
        ) VALUES (
            %(user_id)s, %(action)s, %(table_name)s, %(record_id)s,
            %(old_values)s::jsonb, %(new_values)s::jsonb,
            %(ip_address)s::inet, %(user_agent)s
        )
        RETURNING id
    """
    params = {
        "user_id":    user_id,
        "action":     action,
        "table_name": table_name,
        "record_id":  record_id,
        "old_values": _json(old_values) if old_values else None,
        "new_values": _json(new_values) if new_values else None,
        "ip_address": ip_address,
        "user_agent": user_agent,
    }
    with get_cursor(conn) as cur:
        cur.execute(sql, params)
        return cur.fetchone()["id"]


def get_audit_trail(
    conn: PgConnection,
    table_name: str,
    record_id: int,
    *,
    limit: int = 100,
) -> list[dict[str, Any]]:
    sql = """
        SELECT al.*, u.username, u.email
        FROM audit_log al
        LEFT JOIN users u ON u.id = al.user_id
        WHERE al.table_name = %(table_name)s
          AND al.record_id = %(record_id)s
        ORDER BY al.created_at DESC
        LIMIT %(limit)s
    """
    with get_cursor(conn) as cur:
        cur.execute(sql, {
            "table_name": table_name,
            "record_id":  record_id,
            "limit":      limit,
        })
        return _all_rows(cur)


# ---------------------------------------------------------------------------
# Reporting & analytics
# ---------------------------------------------------------------------------

def get_carrier_summary(conn: PgConnection, carrier_id: int) -> dict[str, Any]:
    """Return aggregate counts for a single carrier."""
    sql = """
        SELECT
            c.id,
            c.company_name,
            c.state,
            c.status,
            (SELECT COUNT(*) FROM drivers    WHERE carrier_id = c.id AND status = 'active') AS active_drivers,
            (SELECT COUNT(*) FROM equipment  WHERE carrier_id = c.id AND status = 'active') AS active_equipment,
            (SELECT COUNT(*) FROM loads      WHERE carrier_id = c.id AND status NOT IN ('delivered','cancelled'))
                AS open_loads,
            (SELECT COUNT(*) FROM loads      WHERE carrier_id = c.id) AS total_loads,
            (SELECT COALESCE(SUM(total_amount), 0)
             FROM invoices WHERE carrier_id = c.id AND status = 'paid') AS total_paid,
            (SELECT COALESCE(SUM(total_amount - paid_amount), 0)
             FROM invoices WHERE carrier_id = c.id AND status NOT IN ('paid','void'))
                AS outstanding_balance
        FROM carriers c
        WHERE c.id = %(carrier_id)s
    """
    with get_cursor(conn) as cur:
        cur.execute(sql, {"carrier_id": carrier_id})
        return _row_or_none(cur) or {}


def get_loads_by_state_summary(conn: PgConnection) -> list[dict[str, Any]]:
    """Return load counts grouped by origin state."""
    sql = """
        SELECT
            origin_state,
            COUNT(*) AS total_loads,
            COUNT(*) FILTER (WHERE status = 'delivered')  AS delivered,
            COUNT(*) FILTER (WHERE status = 'in_transit') AS in_transit,
            COUNT(*) FILTER (WHERE status = 'pending')    AS pending,
            COALESCE(SUM(total_charge), 0)                AS total_revenue
        FROM loads
        GROUP BY origin_state
        ORDER BY total_loads DESC
    """
    with get_cursor(conn) as cur:
        cur.execute(sql)
        return _all_rows(cur)


def get_carrier_load_volume(
    conn: PgConnection,
    *,
    from_date: str | None = None,
    to_date: str | None = None,
    top_n: int = 20,
) -> list[dict[str, Any]]:
    """Return top carriers by load volume in the given date window."""
    conditions = ["l.carrier_id IS NOT NULL"]
    params: dict[str, Any] = {"top_n": top_n}
    if from_date:
        conditions.append("l.pickup_date >= %(from_date)s")
        params["from_date"] = from_date
    if to_date:
        conditions.append("l.pickup_date <= %(to_date)s")
        params["to_date"] = to_date

    where = "WHERE " + " AND ".join(conditions)
    sql = f"""
        SELECT
            c.id AS carrier_id,
            c.company_name,
            c.state,
            COUNT(l.id)                       AS load_count,
            COALESCE(SUM(l.total_charge), 0)  AS total_revenue,
            COALESCE(AVG(l.total_charge), 0)  AS avg_charge
        FROM loads l
        JOIN carriers c ON c.id = l.carrier_id
        {where}
        GROUP BY c.id, c.company_name, c.state
        ORDER BY load_count DESC
        LIMIT %(top_n)s
    """
    with get_cursor(conn) as cur:
        cur.execute(sql, params)
        return _all_rows(cur)


def get_revenue_by_month(
    conn: PgConnection,
    carrier_id: int | None = None,
    *,
    months: int = 12,
) -> list[dict[str, Any]]:
    extra_cond = "AND carrier_id = %(carrier_id)s" if carrier_id else ""
    params: dict[str, Any] = {"months": months}
    if carrier_id:
        params["carrier_id"] = carrier_id

    sql = f"""
        SELECT
            DATE_TRUNC('month', invoice_date) AS month,
            COUNT(*)                          AS invoice_count,
            SUM(total_amount)                 AS billed,
            SUM(paid_amount)                  AS collected,
            SUM(total_amount - paid_amount)   AS outstanding
        FROM invoices
        WHERE invoice_date >= CURRENT_DATE - INTERVAL '1 month' * %(months)s
          AND status != 'void'
          {extra_cond}
        GROUP BY 1
        ORDER BY 1 DESC
    """
    with get_cursor(conn) as cur:
        cur.execute(sql, params)
        return _all_rows(cur)


def get_compliance_dashboard(conn: PgConnection) -> dict[str, Any]:
    """Return counts of expiring/expired items across licenses, insurance, docs."""
    sql = """
        SELECT
            (SELECT COUNT(*) FROM drivers
             WHERE license_expiry < CURRENT_DATE AND status = 'active')
                AS expired_licenses,
            (SELECT COUNT(*) FROM drivers
             WHERE license_expiry BETWEEN CURRENT_DATE AND CURRENT_DATE + 30
               AND status = 'active')
                AS expiring_licenses_30d,
            (SELECT COUNT(*) FROM insurance_policies
             WHERE expiration_date < CURRENT_DATE AND active = TRUE)
                AS expired_policies,
            (SELECT COUNT(*) FROM insurance_policies
             WHERE expiration_date BETWEEN CURRENT_DATE AND CURRENT_DATE + 60
               AND active = TRUE)
                AS expiring_policies_60d,
            (SELECT COUNT(*) FROM documents
             WHERE expiry_date < CURRENT_DATE AND status = 'active')
                AS expired_documents,
            (SELECT COUNT(*) FROM equipment
             WHERE next_inspection < CURRENT_DATE AND status = 'active')
                AS overdue_inspections
    """
    with get_cursor(conn) as cur:
        cur.execute(sql)
        return dict(cur.fetchone())
