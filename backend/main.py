"""FastAPI application for the Company Census Carriers service.

Endpoints:
    GET    /carriers          — search/filter carriers
    GET    /carriers/{id}     — get single carrier
    DELETE /carriers/{id}     — delete a carrier
    PUT    /carriers/{id}/insurance — replace insurance policy
    POST   /carriers/bulk     — bulk upsert carriers
"""

from __future__ import annotations

import os
from contextlib import asynccontextmanager
from typing import Any, AsyncGenerator

import psycopg2
from fastapi import Depends, FastAPI, HTTPException, Query, status
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field, field_validator

from database import (
    bulk_upsert_carriers,
    count_carriers,
    create_connection,
    delete_carrier,
    get_carrier_by_id,
    init_schema,
    search_carriers,
    update_insurance,
    upsert_carrier,
)

# ---------------------------------------------------------------------------
# Application lifespan
# ---------------------------------------------------------------------------

_db_conn: psycopg2.extensions.connection | None = None


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    global _db_conn
    _db_conn = create_connection()
    init_schema(_db_conn)
    yield
    if _db_conn and not _db_conn.closed:
        _db_conn.close()


app = FastAPI(
    title="Census Carriers API",
    version="1.0.0",
    description="REST API for managing company census carrier records.",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=os.environ.get("CORS_ORIGINS", "*").split(","),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------------------------------------------------------------------------
# DB dependency
# ---------------------------------------------------------------------------

def get_db() -> psycopg2.extensions.connection:
    if _db_conn is None or _db_conn.closed:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database connection unavailable.",
        )
    return _db_conn


# ---------------------------------------------------------------------------
# Pydantic models
# ---------------------------------------------------------------------------

class InsurancePolicyIn(BaseModel):
    policy_number: str | None = None
    provider: str | None = None
    coverage_type: str | None = None
    coverage_amount: float | None = None
    deductible: float | None = None
    premium_annual: float | None = None
    effective_date: str | None = None
    expiration_date: str | None = None
    active: bool = True
    notes: str | None = None

    model_config = {"extra": "allow"}


class CarrierIn(BaseModel):
    duns_number: str = Field(..., min_length=9, max_length=9, pattern=r"^\d{9}$")
    company_name: str = Field(..., min_length=1)
    state: str = Field(..., min_length=2, max_length=2)
    city: str | None = None
    address: str | None = None
    zip_code: str | None = None
    phone: str | None = None
    website: str | None = None
    employee_count: int | None = None
    annual_revenue: int | None = None
    insurance: dict[str, Any] = Field(default_factory=dict)
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("state")
    @classmethod
    def uppercase_state(cls, v: str) -> str:
        return v.upper()

    @field_validator("duns_number")
    @classmethod
    def validate_duns(cls, v: str) -> str:
        if not v.isdigit():
            raise ValueError("duns_number must contain only digits")
        return v


class CarrierOut(BaseModel):
    id: int
    duns_number: str
    company_name: str
    state: str
    city: str | None
    address: str | None
    zip_code: str | None
    phone: str | None
    website: str | None
    employee_count: int | None
    annual_revenue: int | None
    insurance: dict[str, Any]
    metadata: dict[str, Any]
    created_at: Any
    updated_at: Any

    model_config = {"from_attributes": True}


class CarrierListOut(BaseModel):
    total: int
    limit: int
    offset: int
    items: list[CarrierOut]


class BulkUpsertIn(BaseModel):
    carriers: list[CarrierIn]


class BulkUpsertOut(BaseModel):
    upserted: int
    items: list[CarrierOut]


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@app.get("/carriers", response_model=CarrierListOut, tags=["carriers"])
def list_carriers(
    duns_number: str | None = Query(None, description="Exact DUNS number (9 digits)"),
    company_name: str | None = Query(None, description="Full-text search on company name"),
    state: str | None = Query(None, description="Two-letter US state code"),
    city: str | None = Query(None, description="Partial city name match"),
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    db: psycopg2.extensions.connection = Depends(get_db),
) -> CarrierListOut:
    items = search_carriers(
        db,
        duns_number=duns_number,
        company_name=company_name,
        state=state,
        city=city,
        limit=limit,
        offset=offset,
    )
    total = count_carriers(db, state=state, company_name=company_name)
    return CarrierListOut(total=total, limit=limit, offset=offset, items=items)


@app.get("/carriers/{carrier_id}", response_model=CarrierOut, tags=["carriers"])
def get_carrier(
    carrier_id: int,
    db: psycopg2.extensions.connection = Depends(get_db),
) -> CarrierOut:
    row = get_carrier_by_id(db, carrier_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Carrier not found.")
    return row


@app.post("/carriers", response_model=CarrierOut, status_code=status.HTTP_201_CREATED, tags=["carriers"])
def create_or_update_carrier(
    payload: CarrierIn,
    db: psycopg2.extensions.connection = Depends(get_db),
) -> CarrierOut:
    row = upsert_carrier(db, payload.model_dump())
    return row


@app.post("/carriers/bulk", response_model=BulkUpsertOut, tags=["carriers"])
def bulk_upsert(
    payload: BulkUpsertIn,
    db: psycopg2.extensions.connection = Depends(get_db),
) -> BulkUpsertOut:
    rows = bulk_upsert_carriers(db, [c.model_dump() for c in payload.carriers])
    return BulkUpsertOut(upserted=len(rows), items=rows)


@app.put(
    "/carriers/{carrier_id}/insurance",
    response_model=CarrierOut,
    tags=["carriers"],
)
def replace_insurance(
    carrier_id: int,
    policy: InsurancePolicyIn,
    db: psycopg2.extensions.connection = Depends(get_db),
) -> CarrierOut:
    row = update_insurance(db, carrier_id, policy.model_dump(exclude_none=True))
    if row is None:
        raise HTTPException(status_code=404, detail="Carrier not found.")
    return row


@app.delete("/carriers/{carrier_id}", status_code=status.HTTP_204_NO_CONTENT, tags=["carriers"])
def remove_carrier(
    carrier_id: int,
    db: psycopg2.extensions.connection = Depends(get_db),
) -> None:
    deleted = delete_carrier(db, carrier_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Carrier not found.")


# ---------------------------------------------------------------------------
# Health
# ---------------------------------------------------------------------------

@app.get("/health", tags=["meta"])
def health() -> dict[str, str]:
    return {"status": "ok"}
