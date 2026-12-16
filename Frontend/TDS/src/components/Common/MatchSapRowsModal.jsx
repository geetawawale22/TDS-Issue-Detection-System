import { X } from 'lucide-react'
import SearchInput from './SearchInput'
import {
  CORRECTION_ROLE_LABELS, CORRECTION_ROLES_BY_METHOD, RECONCILE_TOLERANCE, correctionEffect, expectedTdsForIssue,
} from '@/utils/correctionLabels'
import { formatCurrency, formatDate } from '@/utils/utils'
import './Corrections.css'

/*
 * Match SAP Rows: the user ticks the SAP rows that correct an issue, gives each
 * a role and saves them as one correction group. Used by Issues · Latest
 * Analysis (rows of the run) and Open Issues (saved SAP lines of every run).
 */

function signedAmount(value) {
  const number = Number(value) || 0
  if (Math.abs(number) < 0.005) return formatCurrency(0)
  return `${number < 0 ? '−' : '+'}${formatCurrency(Math.abs(number))}`
}

export function numberOrNull(value) {
  if (value == null || value === '') return null
  const number = Number(value)
  return Number.isFinite(number) ? number : null
}

// The match list shows at most this many search hits (selected rows always stay).
export const MATCH_ROW_LIMIT = 80

export function stripLeadingZeros(value) {
  return String(value || '').replace(/^0+(?=\d)/, '')
}

export default function MatchSapRowsModal({ issue, rows, matchCount = rows.length, saving = false, subtitle = 'Resolve issue from uploaded SAP entries', emptyText = 'No uploaded rows match the search.', selectedIds, roles = {}, method, remarks, search, onSearch, onToggle, onRoleChange, onMethodChange, onRemarksChange, onClose, onSave }) {
  if (!issue) return null
  const selectedCount = selectedIds.size
  const selectedRows = rows.filter((row) => selectedIds.has(row.id))
  // Live check: TDS applied + what the ticked rows do (by role) against the expected TDS.
  const appliedTds = Math.abs(Number(issue.tdsAmount) || 0)
  const expectedTds = expectedTdsForIssue(issue)
  const selectedEffect = selectedRows.reduce((sum, row) => sum + correctionEffect(roles[row.id], row.tdsAmount), 0)
  const difference = Number((expectedTds - (appliedTds + selectedEffect)).toFixed(2))
  const reconciled = Math.abs(difference) <= RECONCILE_TOLERANCE
  const needsRemark = selectedCount > 0 && !reconciled && !remarks.trim()
  const roleOptions = CORRECTION_ROLES_BY_METHOD[method] || CORRECTION_ROLES_BY_METHOD.DIFFERENCE_ONLY

  return (
    <div className="correction-modal-overlay" onClick={onClose}>
      <div className="correction-modal correction-modal--wide" onClick={(event) => event.stopPropagation()}>
        <div className="correction-modal-header">
          <div>
            <div className="correction-modal-kicker">Match Existing SAP Rows</div>
            <h2>{subtitle}</h2>
            <div className="font-mono correction-modal-doc">Original doc {issue.docNo}</div>
          </div>
          <button className="issue-drawer-close" type="button" onClick={onClose}><X size={16} /></button>
        </div>

        <div className="match-toolbar">
          <SearchInput
            wrapperClassName="search-input--fill"
            value={search}
            onChange={onSearch}
            placeholder="Search SAP doc no. / vendor name / vendor no. / PAN / section"
            aria-label="Search SAP rows by document number or vendor"
          />
          <select className="filter-select" value={method} onChange={(event) => onMethodChange(event.target.value)}>
            <option value="DIFFERENCE_ONLY">Difference only</option>
            <option value="FULL_REVERSAL">Full reversal and fresh deduction</option>
          </select>
        </div>

        <div className="match-summary-strip match-summary-strip--five">
          <div><span>TDS applied</span><strong>{formatCurrency(appliedTds)}</strong></div>
          <div><span>Expected TDS</span><strong>{formatCurrency(expectedTds)}</strong></div>
          <div><span>Needed correction</span><strong>{signedAmount(expectedTds - appliedTds)}</strong></div>
          <div><span>Selected rows ({selectedCount})</span><strong>{signedAmount(selectedEffect)}</strong></div>
          <div className={selectedCount === 0 ? '' : reconciled ? 'match-summary--ok' : 'match-summary--diff'}>
            <span>Difference</span>
            <strong>{selectedCount === 0 ? '—' : reconciled ? 'Reconciled ✓' : `${difference > 0 ? 'Short' : 'Excess'} ${formatCurrency(Math.abs(difference))}`}</strong>
          </div>
        </div>

        <div className="match-row-list">
          <div className="match-row match-row--head">
            <span></span>
            <span>Doc No.</span>
            <span>Vendor</span>
            <span>Section</span>
            <span>Base</span>
            <span>TDS</span>
            <span>Date</span>
            <span>Role</span>
          </div>
          {rows.length === 0 ? (
            <div className="match-empty">{emptyText}</div>
          ) : rows.map((row) => (
            <label className="match-row" key={row.id}>
              <input type="checkbox" checked={selectedIds.has(row.id)} onChange={() => onToggle(row.id)} />
              <span className="font-mono">{row.docNo}</span>
              <span>{row.vendor || '—'}</span>
              <span className="font-mono">{row.section || '—'}</span>
              <span className="font-mono">{formatCurrency(row.baseAmount)}</span>
              <span className="font-mono">{formatCurrency(row.tdsAmount)}</span>
              <span>{formatDate(row.postingDate || row.date)}</span>
              {selectedIds.has(row.id) ? (
                <select className="filter-select match-role-select" value={roles[row.id] || roleOptions[0]}
                  aria-label={`Role of SAP row ${row.docNo}`}
                  onChange={(event) => onRoleChange(row.id, event.target.value)}>
                  {roleOptions.map((role) => <option key={role} value={role}>{CORRECTION_ROLE_LABELS[role]}</option>)}
                </select>
              ) : <span className="match-role-empty">—</span>}
            </label>
          ))}
        </div>
        {matchCount > MATCH_ROW_LIMIT && (
          <div className="match-limit-note">
            Showing the first {MATCH_ROW_LIMIT} of {matchCount.toLocaleString()} matching rows. Narrow the search to find others.
          </div>
        )}

        <label className="correction-field">
          <span>Remarks</span>
          <textarea value={remarks} onChange={(event) => onRemarksChange(event.target.value)} placeholder="Why these SAP rows resolve the issue" />
        </label>
        {needsRemark && (
          <div className="match-remark-hint">
            The selected rows leave a difference of {formatCurrency(Math.abs(difference))}. Explain it in Remarks to save, or change the rows / roles.
          </div>
        )}

        <div className="correction-modal-actions">
          <button className="btn btn-outline" type="button" onClick={onClose}>Cancel</button>
          <button className="btn btn-primary" type="button" disabled={selectedCount === 0 || saving || needsRemark} onClick={onSave}>{saving ? 'Saving…' : 'Save matched group'}</button>
        </div>
      </div>
    </div>
  )
}


/** Starting role for a newly ticked row; the user can change it in the Role column. */
export function defaultMatchRole(method, roles, selectedIds) {
  if (method !== 'FULL_REVERSAL') return 'ADDITIONAL_DEDUCTION'
  const hasReversal = [...selectedIds].some((id) => roles[id] === 'REVERSAL')
  return hasReversal ? 'FRESH_DEDUCTION' : 'REVERSAL'
}

/** The issue as the correction register (POST /corrections, /corrections/not-an-issue) takes it. */
export function correctionIssuePayload(issue) {
  return {
    issueKey: issue.issueKey || null,
    companyCode: issue.companyCode || null,
    fiscalYear: issue.fiscalYear || null,
    docNo: String(issue.docNo || ''),
    lineItem: issue.lineItem || null,
    category: issue.category || null,
    vendor: issue.vendor || null,
    vendorId: issue.vendorId || null,
    vendorPan: issue.vendorPan || null,
    section: issue.section || null,
    baseAmount: numberOrNull(issue.baseAmount),
    appliedRate: numberOrNull(issue.appliedRate),
    expectedRate: numberOrNull(issue.expectedRate),
    tdsAmount: numberOrNull(issue.tdsAmount),
    taxImpact: numberOrNull(issue.taxImpact),
  }
}

/** One ticked SAP row as a correction entry. */
export function correctionEntryPayload(row, role) {
  return {
    role,
    docNo: String(row.docNo || ''),
    companyCode: row.companyCode || null,
    fiscalYear: row.fiscalYear || null,
    lineItem: row.lineItem || null,
    docType: row.docType || null,
    postingDate: row.postingDate || row.date || null,
    vendor: row.vendor || null,
    vendorId: row.vendorId || null,
    section: row.section || null,
    baseAmount: numberOrNull(row.baseAmount),
    appliedRate: numberOrNull(row.appliedRate),
    tdsAmount: numberOrNull(row.tdsAmount),
  }
}
