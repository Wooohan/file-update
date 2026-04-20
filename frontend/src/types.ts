// Types for the Company Census Carriers feature

export interface InsurancePolicy {
  policyNumber?: string;
  provider?: string;
  coverageType?: string;
  coverageAmount?: number;
  deductible?: number;
  premiumAnnual?: number;
  effectiveDate?: string;
  expirationDate?: string;
  active?: boolean;
  notes?: string;
  [key: string]: unknown;
}

export interface CarrierData {
  id: number;
  dunsNumber: string;
  companyName: string;
  state: string;
  city?: string;
  address?: string;
  zipCode?: string;
  phone?: string;
  website?: string;
  employeeCount?: number;
  annualRevenue?: number;
  insurance: InsurancePolicy;
  metadata: Record<string, unknown>;
  createdAt: string;
  updatedAt: string;
}

export interface CarrierFilters {
  dunsNumber?: string;
  companyName?: string;
  state?: string;
  city?: string;
  limit?: number;
  offset?: number;
}

export interface CarrierListResponse {
  total: number;
  limit: number;
  offset: number;
  items: CarrierData[];
}

export interface BulkUpsertResponse {
  upserted: number;
  items: CarrierData[];
}

/** Shape accepted by POST /carriers and PUT /carriers/{id}/insurance */
export interface CarrierInput {
  dunsNumber: string;
  companyName: string;
  state: string;
  city?: string;
  address?: string;
  zipCode?: string;
  phone?: string;
  website?: string;
  employeeCount?: number;
  annualRevenue?: number;
  insurance?: InsurancePolicy;
  metadata?: Record<string, unknown>;
}
