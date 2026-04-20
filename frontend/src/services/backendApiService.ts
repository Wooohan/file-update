/**
 * REST client for the Census Carriers FastAPI backend.
 *
 * Handles snake_case ↔ camelCase conversion so callers always
 * work with camelCase objects regardless of what the API sends.
 */

import type {
  BulkUpsertResponse,
  CarrierData,
  CarrierFilters,
  CarrierInput,
  CarrierListResponse,
  InsurancePolicy,
} from '../types';

const BASE_URL = process.env.REACT_APP_API_URL ?? 'http://localhost:8000';

// ---------------------------------------------------------------------------
// Case conversion helpers
// ---------------------------------------------------------------------------

function toSnakeCase(str: string): string {
  return str.replace(/[A-Z]/g, (c) => `_${c.toLowerCase()}`);
}

function toCamelCase(str: string): string {
  return str.replace(/_([a-z])/g, (_, c: string) => c.toUpperCase());
}

function objectToSnake(obj: Record<string, unknown>): Record<string, unknown> {
  return Object.fromEntries(
    Object.entries(obj).map(([k, v]) => [
      toSnakeCase(k),
      v !== null && typeof v === 'object' && !Array.isArray(v)
        ? objectToSnake(v as Record<string, unknown>)
        : v,
    ])
  );
}

function objectToCamel(obj: Record<string, unknown>): Record<string, unknown> {
  return Object.fromEntries(
    Object.entries(obj).map(([k, v]) => [
      toCamelCase(k),
      v !== null && typeof v === 'object' && !Array.isArray(v)
        ? objectToCamel(v as Record<string, unknown>)
        : v,
    ])
  );
}

function rowToCamel(row: Record<string, unknown>): CarrierData {
  const camel = objectToCamel(row);
  return {
    ...camel,
    insurance: camel.insurance
      ? objectToCamel(camel.insurance as Record<string, unknown>)
      : {},
  } as CarrierData;
}

// ---------------------------------------------------------------------------
// HTTP helpers
// ---------------------------------------------------------------------------

async function request<T>(
  path: string,
  options: RequestInit = {}
): Promise<T> {
  const url = `${BASE_URL}${path}`;
  const res = await fetch(url, {
    headers: { 'Content-Type': 'application/json', ...options.headers },
    ...options,
  });

  if (!res.ok) {
    const text = await res.text().catch(() => res.statusText);
    throw new Error(`API ${res.status}: ${text}`);
  }

  if (res.status === 204) return undefined as unknown as T;
  return res.json() as Promise<T>;
}

function buildQueryString(filters: CarrierFilters): string {
  const params = new URLSearchParams();
  if (filters.dunsNumber)  params.set('duns_number',   filters.dunsNumber);
  if (filters.companyName) params.set('company_name',  filters.companyName);
  if (filters.state)       params.set('state',         filters.state);
  if (filters.city)        params.set('city',          filters.city);
  if (filters.limit  != null) params.set('limit',  String(filters.limit));
  if (filters.offset != null) params.set('offset', String(filters.offset));
  const qs = params.toString();
  return qs ? `?${qs}` : '';
}

// ---------------------------------------------------------------------------
// Public API
// ---------------------------------------------------------------------------

export async function fetchCarriers(
  filters: CarrierFilters = {}
): Promise<CarrierListResponse> {
  const qs = buildQueryString(filters);
  const raw = await request<Record<string, unknown>>(`/carriers${qs}`);
  return {
    total:  raw.total as number,
    limit:  raw.limit as number,
    offset: raw.offset as number,
    items:  (raw.items as Record<string, unknown>[]).map(rowToCamel),
  };
}

export async function fetchCarrier(id: number): Promise<CarrierData> {
  const raw = await request<Record<string, unknown>>(`/carriers/${id}`);
  return rowToCamel(raw);
}

export async function createOrUpdateCarrier(
  carrier: CarrierInput
): Promise<CarrierData> {
  const body = objectToSnake(carrier as unknown as Record<string, unknown>);
  const raw = await request<Record<string, unknown>>('/carriers', {
    method: 'POST',
    body: JSON.stringify(body),
  });
  return rowToCamel(raw);
}

export async function bulkUpsertCarriers(
  carriers: CarrierInput[]
): Promise<BulkUpsertResponse> {
  const body = {
    carriers: carriers.map((c) =>
      objectToSnake(c as unknown as Record<string, unknown>)
    ),
  };
  const raw = await request<Record<string, unknown>>('/carriers/bulk', {
    method: 'POST',
    body: JSON.stringify(body),
  });
  return {
    upserted: raw.upserted as number,
    items:    (raw.items as Record<string, unknown>[]).map(rowToCamel),
  };
}

export async function updateInsurance(
  carrierId: number,
  policy: InsurancePolicy
): Promise<CarrierData> {
  const body = objectToSnake(policy as unknown as Record<string, unknown>);
  const raw = await request<Record<string, unknown>>(
    `/carriers/${carrierId}/insurance`,
    { method: 'PUT', body: JSON.stringify(body) }
  );
  return rowToCamel(raw);
}

export async function deleteCarrier(id: number): Promise<void> {
  await request<void>(`/carriers/${id}`, { method: 'DELETE' });
}
