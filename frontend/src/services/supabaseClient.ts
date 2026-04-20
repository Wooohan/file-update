/**
 * Supabase client for the Census Carriers table.
 *
 * Column mapping (Supabase/PostgreSQL snake_case → camelCase):
 *   id             → id
 *   duns_number    → dunsNumber
 *   company_name   → companyName
 *   state          → state
 *   city           → city
 *   address        → address
 *   zip_code       → zipCode
 *   phone          → phone
 *   website        → website
 *   employee_count → employeeCount
 *   annual_revenue → annualRevenue
 *   insurance      → insurance  (JSONB)
 *   metadata       → metadata   (JSONB)
 *   created_at     → createdAt
 *   updated_at     → updatedAt
 */

import { createClient, SupabaseClient } from '@supabase/supabase-js';
import type { CarrierData, CarrierFilters, InsurancePolicy } from '../types';

const SUPABASE_URL = process.env.REACT_APP_SUPABASE_URL ?? '';
const SUPABASE_ANON_KEY = process.env.REACT_APP_SUPABASE_ANON_KEY ?? '';

export const supabase: SupabaseClient = createClient(
  SUPABASE_URL,
  SUPABASE_ANON_KEY
);

const TABLE = 'carriers';

// ---------------------------------------------------------------------------
// Column mapping helpers
// ---------------------------------------------------------------------------

/** Map a database row (snake_case keys) to the CarrierData shape. */
function rowToCarrier(row: Record<string, unknown>): CarrierData {
  return {
    id:            row.id as number,
    dunsNumber:    row.duns_number as string,
    companyName:   row.company_name as string,
    state:         row.state as string,
    city:          row.city as string | undefined,
    address:       row.address as string | undefined,
    zipCode:       row.zip_code as string | undefined,
    phone:         row.phone as string | undefined,
    website:       row.website as string | undefined,
    employeeCount: row.employee_count as number | undefined,
    annualRevenue: row.annual_revenue as number | undefined,
    insurance:     (row.insurance ?? {}) as InsurancePolicy,
    metadata:      (row.metadata ?? {}) as Record<string, unknown>,
    createdAt:     row.created_at as string,
    updatedAt:     row.updated_at as string,
  };
}

/** Map a CarrierData / partial CarrierData object back to DB column names. */
function carrierToRow(
  carrier: Partial<CarrierData>
): Record<string, unknown> {
  const row: Record<string, unknown> = {};
  if (carrier.dunsNumber    !== undefined) row.duns_number    = carrier.dunsNumber;
  if (carrier.companyName   !== undefined) row.company_name   = carrier.companyName;
  if (carrier.state         !== undefined) row.state          = carrier.state;
  if (carrier.city          !== undefined) row.city           = carrier.city;
  if (carrier.address       !== undefined) row.address        = carrier.address;
  if (carrier.zipCode       !== undefined) row.zip_code       = carrier.zipCode;
  if (carrier.phone         !== undefined) row.phone          = carrier.phone;
  if (carrier.website       !== undefined) row.website        = carrier.website;
  if (carrier.employeeCount !== undefined) row.employee_count = carrier.employeeCount;
  if (carrier.annualRevenue !== undefined) row.annual_revenue = carrier.annualRevenue;
  if (carrier.insurance     !== undefined) row.insurance      = carrier.insurance;
  if (carrier.metadata      !== undefined) row.metadata       = carrier.metadata;
  return row;
}

// ---------------------------------------------------------------------------
// Query helpers
// ---------------------------------------------------------------------------

function throwOnError<T>(
  result: { data: T | null; error: { message: string } | null }
): T {
  if (result.error) throw new Error(result.error.message);
  return result.data as T;
}

// ---------------------------------------------------------------------------
// Public API
// ---------------------------------------------------------------------------

export async function sbFetchCarriers(
  filters: CarrierFilters = {}
): Promise<{ total: number; items: CarrierData[] }> {
  const limit  = filters.limit  ?? 50;
  const offset = filters.offset ?? 0;

  let query = supabase
    .from(TABLE)
    .select('*', { count: 'exact' })
    .range(offset, offset + limit - 1)
    .order('company_name');

  if (filters.dunsNumber)  query = query.eq('duns_number', filters.dunsNumber);
  if (filters.state)       query = query.eq('state', filters.state.toUpperCase());
  if (filters.city)        query = query.ilike('city', `%${filters.city}%`);
  if (filters.companyName) query = query.textSearch('company_name', filters.companyName);

  const { data, error, count } = await query;
  if (error) throw new Error(error.message);

  return {
    total: count ?? 0,
    items: (data ?? []).map(rowToCarrier),
  };
}

export async function sbFetchCarrier(id: number): Promise<CarrierData> {
  const result = await supabase
    .from(TABLE)
    .select('*')
    .eq('id', id)
    .single();
  const row = throwOnError(result);
  return rowToCarrier(row as Record<string, unknown>);
}

export async function sbFetchCarrierByDuns(
  dunsNumber: string
): Promise<CarrierData | null> {
  const { data, error } = await supabase
    .from(TABLE)
    .select('*')
    .eq('duns_number', dunsNumber)
    .maybeSingle();
  if (error) throw new Error(error.message);
  return data ? rowToCarrier(data as Record<string, unknown>) : null;
}

export async function sbUpsertCarrier(
  carrier: Partial<CarrierData> & { dunsNumber: string; companyName: string; state: string }
): Promise<CarrierData> {
  const row = carrierToRow(carrier);
  const result = await supabase
    .from(TABLE)
    .upsert(row, { onConflict: 'duns_number' })
    .select()
    .single();
  const saved = throwOnError(result);
  return rowToCarrier(saved as Record<string, unknown>);
}

export async function sbUpdateInsurance(
  id: number,
  insurance: InsurancePolicy
): Promise<CarrierData> {
  const result = await supabase
    .from(TABLE)
    .update({ insurance })
    .eq('id', id)
    .select()
    .single();
  const updated = throwOnError(result);
  return rowToCarrier(updated as Record<string, unknown>);
}

export async function sbDeleteCarrier(id: number): Promise<void> {
  const { error } = await supabase.from(TABLE).delete().eq('id', id);
  if (error) throw new Error(error.message);
}
