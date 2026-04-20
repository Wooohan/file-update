import React, { useCallback, useEffect, useState } from 'react';
import { fetchCarriers, deleteCarrier } from '../services/backendApiService';
import type { CarrierData, CarrierFilters, InsurancePolicy } from '../types';

// ---------------------------------------------------------------------------
// US states for the state dropdown
// ---------------------------------------------------------------------------
const US_STATES: { code: string; name: string }[] = [
  { code: 'AL', name: 'Alabama' }, { code: 'AK', name: 'Alaska' },
  { code: 'AZ', name: 'Arizona' }, { code: 'AR', name: 'Arkansas' },
  { code: 'CA', name: 'California' }, { code: 'CO', name: 'Colorado' },
  { code: 'CT', name: 'Connecticut' }, { code: 'DE', name: 'Delaware' },
  { code: 'FL', name: 'Florida' }, { code: 'GA', name: 'Georgia' },
  { code: 'HI', name: 'Hawaii' }, { code: 'ID', name: 'Idaho' },
  { code: 'IL', name: 'Illinois' }, { code: 'IN', name: 'Indiana' },
  { code: 'IA', name: 'Iowa' }, { code: 'KS', name: 'Kansas' },
  { code: 'KY', name: 'Kentucky' }, { code: 'LA', name: 'Louisiana' },
  { code: 'ME', name: 'Maine' }, { code: 'MD', name: 'Maryland' },
  { code: 'MA', name: 'Massachusetts' }, { code: 'MI', name: 'Michigan' },
  { code: 'MN', name: 'Minnesota' }, { code: 'MS', name: 'Mississippi' },
  { code: 'MO', name: 'Missouri' }, { code: 'MT', name: 'Montana' },
  { code: 'NE', name: 'Nebraska' }, { code: 'NV', name: 'Nevada' },
  { code: 'NH', name: 'New Hampshire' }, { code: 'NJ', name: 'New Jersey' },
  { code: 'NM', name: 'New Mexico' }, { code: 'NY', name: 'New York' },
  { code: 'NC', name: 'North Carolina' }, { code: 'ND', name: 'North Dakota' },
  { code: 'OH', name: 'Ohio' }, { code: 'OK', name: 'Oklahoma' },
  { code: 'OR', name: 'Oregon' }, { code: 'PA', name: 'Pennsylvania' },
  { code: 'RI', name: 'Rhode Island' }, { code: 'SC', name: 'South Carolina' },
  { code: 'SD', name: 'South Dakota' }, { code: 'TN', name: 'Tennessee' },
  { code: 'TX', name: 'Texas' }, { code: 'UT', name: 'Utah' },
  { code: 'VT', name: 'Vermont' }, { code: 'VA', name: 'Virginia' },
  { code: 'WA', name: 'Washington' }, { code: 'WV', name: 'West Virginia' },
  { code: 'WI', name: 'Wisconsin' }, { code: 'WY', name: 'Wyoming' },
];

// ---------------------------------------------------------------------------
// InsuranceDetail — renders fields within the detail modal
// ---------------------------------------------------------------------------
function InsuranceDetail({ policy }: { policy: InsurancePolicy }) {
  const fields: { label: string; value: unknown }[] = [
    { label: 'Policy Number',   value: policy.policyNumber },
    { label: 'Provider',        value: policy.provider },
    { label: 'Coverage Type',   value: policy.coverageType },
    { label: 'Coverage Amount', value: policy.coverageAmount != null ? `$${policy.coverageAmount.toLocaleString()}` : undefined },
    { label: 'Deductible',      value: policy.deductible    != null ? `$${policy.deductible.toLocaleString()}`    : undefined },
    { label: 'Annual Premium',  value: policy.premiumAnnual != null ? `$${policy.premiumAnnual.toLocaleString()}` : undefined },
    { label: 'Effective Date',  value: policy.effectiveDate },
    { label: 'Expiry Date',     value: policy.expirationDate },
    { label: 'Active',          value: policy.active != null ? (policy.active ? 'Yes' : 'No') : undefined },
    { label: 'Notes',           value: policy.notes },
  ];

  const visible = fields.filter((f) => f.value != null && f.value !== '');

  if (visible.length === 0) {
    return <p style={styles.emptyMsg}>No insurance information on file.</p>;
  }

  return (
    <dl style={styles.dl}>
      {visible.map(({ label, value }) => (
        <React.Fragment key={label}>
          <dt style={styles.dt}>{label}</dt>
          <dd style={styles.dd}>{String(value)}</dd>
        </React.Fragment>
      ))}
    </dl>
  );
}

// ---------------------------------------------------------------------------
// CarrierDetailModal
// ---------------------------------------------------------------------------
interface ModalProps {
  carrier: CarrierData;
  onClose: () => void;
  onDelete: (id: number) => void;
}

function CarrierDetailModal({ carrier, onClose, onDelete }: ModalProps) {
  const handleDelete = () => {
    if (window.confirm(`Delete carrier "${carrier.companyName}"?`)) {
      onDelete(carrier.id);
    }
  };

  return (
    <div style={styles.overlay} onClick={onClose} role="dialog" aria-modal="true">
      <div style={styles.modal} onClick={(e) => e.stopPropagation()}>
        <button style={styles.closeBtn} onClick={onClose} aria-label="Close">✕</button>

        <h2 style={styles.modalTitle}>{carrier.companyName}</h2>

        <section>
          <h3 style={styles.sectionTitle}>Company Details</h3>
          <dl style={styles.dl}>
            <dt style={styles.dt}>DUNS</dt>
            <dd style={styles.dd}>{carrier.dunsNumber}</dd>

            <dt style={styles.dt}>State</dt>
            <dd style={styles.dd}>{carrier.state}</dd>

            {carrier.city && (
              <>
                <dt style={styles.dt}>City</dt>
                <dd style={styles.dd}>{carrier.city}</dd>
              </>
            )}
            {carrier.address && (
              <>
                <dt style={styles.dt}>Address</dt>
                <dd style={styles.dd}>{carrier.address}</dd>
              </>
            )}
            {carrier.zipCode && (
              <>
                <dt style={styles.dt}>ZIP</dt>
                <dd style={styles.dd}>{carrier.zipCode}</dd>
              </>
            )}
            {carrier.phone && (
              <>
                <dt style={styles.dt}>Phone</dt>
                <dd style={styles.dd}>{carrier.phone}</dd>
              </>
            )}
            {carrier.website && (
              <>
                <dt style={styles.dt}>Website</dt>
                <dd style={styles.dd}>
                  <a href={carrier.website} target="_blank" rel="noreferrer">
                    {carrier.website}
                  </a>
                </dd>
              </>
            )}
            {carrier.employeeCount != null && (
              <>
                <dt style={styles.dt}>Employees</dt>
                <dd style={styles.dd}>{carrier.employeeCount.toLocaleString()}</dd>
              </>
            )}
            {carrier.annualRevenue != null && (
              <>
                <dt style={styles.dt}>Annual Revenue</dt>
                <dd style={styles.dd}>${carrier.annualRevenue.toLocaleString()}</dd>
              </>
            )}
          </dl>
        </section>

        <section>
          <h3 style={styles.sectionTitle}>Insurance Policy</h3>
          <InsuranceDetail policy={carrier.insurance} />
        </section>

        <div style={styles.modalFooter}>
          <button style={styles.deleteBtn} onClick={handleDelete}>
            Delete Carrier
          </button>
          <button style={styles.secondaryBtn} onClick={onClose}>
            Close
          </button>
        </div>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Main CarrierSearch component
// ---------------------------------------------------------------------------
export default function CarrierSearch() {
  const [filters, setFilters] = useState<CarrierFilters>({ limit: 20, offset: 0 });
  const [draftFilters, setDraftFilters] = useState<CarrierFilters>({});

  const [carriers, setCarriers] = useState<CarrierData[]>([]);
  const [total, setTotal]       = useState(0);
  const [loading, setLoading]   = useState(false);
  const [error, setError]       = useState<string | null>(null);

  const [selected, setSelected] = useState<CarrierData | null>(null);

  const load = useCallback(async (f: CarrierFilters) => {
    setLoading(true);
    setError(null);
    try {
      const res = await fetchCarriers(f);
      setCarriers(res.items);
      setTotal(res.total);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load(filters);
  }, [filters, load]);

  const handleSearch = (e: React.FormEvent) => {
    e.preventDefault();
    setFilters({ ...draftFilters, limit: 20, offset: 0 });
  };

  const handleClear = () => {
    setDraftFilters({});
    setFilters({ limit: 20, offset: 0 });
  };

  const handleDelete = async (id: number) => {
    try {
      await deleteCarrier(id);
      setSelected(null);
      load(filters);
    } catch (err) {
      setError((err as Error).message);
    }
  };

  const page     = Math.floor((filters.offset ?? 0) / (filters.limit ?? 20));
  const pageSize = filters.limit ?? 20;
  const totalPages = Math.ceil(total / pageSize);

  return (
    <div style={styles.container}>
      <h1 style={styles.heading}>Census Carrier Search</h1>

      {/* Search form */}
      <form onSubmit={handleSearch} style={styles.form}>
        <div style={styles.formRow}>
          <label style={styles.label}>
            DUNS Number
            <input
              style={styles.input}
              type="text"
              maxLength={9}
              pattern="\d{9}"
              placeholder="e.g. 123456789"
              value={draftFilters.dunsNumber ?? ''}
              onChange={(e) =>
                setDraftFilters((f) => ({ ...f, dunsNumber: e.target.value || undefined }))
              }
            />
          </label>

          <label style={styles.label}>
            Company Name
            <input
              style={styles.input}
              type="text"
              placeholder="Search by name"
              value={draftFilters.companyName ?? ''}
              onChange={(e) =>
                setDraftFilters((f) => ({ ...f, companyName: e.target.value || undefined }))
              }
            />
          </label>

          <label style={styles.label}>
            State
            <select
              style={styles.input}
              value={draftFilters.state ?? ''}
              onChange={(e) =>
                setDraftFilters((f) => ({ ...f, state: e.target.value || undefined }))
              }
            >
              <option value="">All states</option>
              {US_STATES.map((s) => (
                <option key={s.code} value={s.code}>
                  {s.code} — {s.name}
                </option>
              ))}
            </select>
          </label>

          <label style={styles.label}>
            City
            <input
              style={styles.input}
              type="text"
              placeholder="City"
              value={draftFilters.city ?? ''}
              onChange={(e) =>
                setDraftFilters((f) => ({ ...f, city: e.target.value || undefined }))
              }
            />
          </label>
        </div>

        <div style={styles.formActions}>
          <button type="submit" style={styles.primaryBtn}>Search</button>
          <button type="button" style={styles.secondaryBtn} onClick={handleClear}>
            Clear
          </button>
        </div>
      </form>

      {/* Status bar */}
      {!loading && !error && (
        <p style={styles.status}>
          {total === 0
            ? 'No carriers found.'
            : `Showing ${carriers.length} of ${total} carriers`}
        </p>
      )}
      {loading && <p style={styles.status}>Loading…</p>}
      {error   && <p style={{ ...styles.status, color: '#c00' }}>Error: {error}</p>}

      {/* Results table */}
      {carriers.length > 0 && (
        <div style={styles.tableWrapper}>
          <table style={styles.table}>
            <thead>
              <tr>
                <th style={styles.th}>DUNS</th>
                <th style={styles.th}>Company Name</th>
                <th style={styles.th}>State</th>
                <th style={styles.th}>City</th>
                <th style={styles.th}>Insurance Active</th>
                <th style={styles.th}></th>
              </tr>
            </thead>
            <tbody>
              {carriers.map((c) => (
                <tr key={c.id} style={styles.tr}>
                  <td style={styles.td}>{c.dunsNumber}</td>
                  <td style={styles.td}>{c.companyName}</td>
                  <td style={styles.td}>{c.state}</td>
                  <td style={styles.td}>{c.city ?? '—'}</td>
                  <td style={styles.td}>
                    {c.insurance?.active === true
                      ? 'Yes'
                      : c.insurance?.active === false
                      ? 'No'
                      : '—'}
                  </td>
                  <td style={styles.td}>
                    <button
                      style={styles.linkBtn}
                      onClick={() => setSelected(c)}
                    >
                      View
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {/* Pagination */}
      {totalPages > 1 && (
        <div style={styles.pagination}>
          <button
            style={styles.secondaryBtn}
            disabled={page === 0}
            onClick={() =>
              setFilters((f) => ({ ...f, offset: Math.max(0, (f.offset ?? 0) - pageSize) }))
            }
          >
            Previous
          </button>
          <span style={{ margin: '0 12px' }}>
            Page {page + 1} of {totalPages}
          </span>
          <button
            style={styles.secondaryBtn}
            disabled={page + 1 >= totalPages}
            onClick={() =>
              setFilters((f) => ({ ...f, offset: (f.offset ?? 0) + pageSize }))
            }
          >
            Next
          </button>
        </div>
      )}

      {/* Detail modal */}
      {selected && (
        <CarrierDetailModal
          carrier={selected}
          onClose={() => setSelected(null)}
          onDelete={handleDelete}
        />
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Inline styles (no external CSS dependency)
// ---------------------------------------------------------------------------
const styles: Record<string, React.CSSProperties> = {
  container:    { fontFamily: 'system-ui, sans-serif', maxWidth: 960, margin: '0 auto', padding: '24px 16px' },
  heading:      { fontSize: 24, fontWeight: 700, marginBottom: 20 },
  form:         { background: '#f8f9fa', borderRadius: 8, padding: 16, marginBottom: 20 },
  formRow:      { display: 'flex', gap: 12, flexWrap: 'wrap' },
  label:        { display: 'flex', flexDirection: 'column', gap: 4, fontSize: 13, fontWeight: 600, flex: '1 1 180px' },
  input:        { fontFamily: 'inherit', fontSize: 14, padding: '6px 8px', borderRadius: 4, border: '1px solid #ccc' },
  formActions:  { display: 'flex', gap: 8, marginTop: 12 },
  status:       { color: '#555', marginBottom: 12 },
  tableWrapper: { overflowX: 'auto' },
  table:        { width: '100%', borderCollapse: 'collapse' },
  th:           { background: '#e9ecef', padding: '8px 12px', textAlign: 'left', fontSize: 13, fontWeight: 700, borderBottom: '2px solid #dee2e6' },
  tr:           { borderBottom: '1px solid #dee2e6' },
  td:           { padding: '8px 12px', fontSize: 13 },
  pagination:   { display: 'flex', alignItems: 'center', marginTop: 16 },
  primaryBtn:   { background: '#0d6efd', color: '#fff', border: 'none', borderRadius: 4, padding: '8px 16px', cursor: 'pointer', fontSize: 14 },
  secondaryBtn: { background: '#6c757d', color: '#fff', border: 'none', borderRadius: 4, padding: '8px 16px', cursor: 'pointer', fontSize: 14 },
  deleteBtn:    { background: '#dc3545', color: '#fff', border: 'none', borderRadius: 4, padding: '8px 16px', cursor: 'pointer', fontSize: 14 },
  linkBtn:      { background: 'none', border: 'none', color: '#0d6efd', cursor: 'pointer', fontSize: 13, textDecoration: 'underline', padding: 0 },
  overlay:      { position: 'fixed', inset: 0, background: 'rgba(0,0,0,0.5)', display: 'flex', alignItems: 'center', justifyContent: 'center', zIndex: 1000 },
  modal:        { background: '#fff', borderRadius: 8, padding: 28, maxWidth: 600, width: '90%', maxHeight: '85vh', overflowY: 'auto', position: 'relative' },
  closeBtn:     { position: 'absolute', top: 12, right: 12, background: 'none', border: 'none', fontSize: 20, cursor: 'pointer', lineHeight: 1 },
  modalTitle:   { fontSize: 20, fontWeight: 700, marginBottom: 16, paddingRight: 32 },
  sectionTitle: { fontSize: 14, fontWeight: 700, color: '#495057', borderBottom: '1px solid #dee2e6', paddingBottom: 4, marginTop: 20 },
  dl:           { display: 'grid', gridTemplateColumns: '160px 1fr', gap: '4px 12px', marginTop: 8 },
  dt:           { fontWeight: 600, fontSize: 13, color: '#6c757d' },
  dd:           { fontSize: 13, margin: 0 },
  emptyMsg:     { fontSize: 13, color: '#6c757d', fontStyle: 'italic' },
  modalFooter:  { display: 'flex', gap: 8, justifyContent: 'flex-end', marginTop: 24 },
};
