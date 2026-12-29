import { useState } from 'react'
import { CircleSlash, X } from 'lucide-react'
import { getIssueTypeText } from '@/data/issueTypes'
import { formatCurrency } from '@/utils/utils'
import './Corrections.css'

/**
 * Confirm that the rules raised an issue wrongly. The reason is required; the
 * issue then counts as passed and Correction Center lists who marked it.
 */
export default function NotAnIssueDialog({ issue, saving = false, onClose, onConfirm }) {
  const [reason, setReason] = useState('')
  if (!issue) return null
  return (
    <div className="correction-modal-overlay" onClick={saving ? undefined : onClose}>
      <div className="correction-modal" role="dialog" aria-modal="true" aria-label="Mark as not an issue" onClick={(event) => event.stopPropagation()}>
        <div className="correction-modal-header">
          <div>
            <div className="correction-modal-kicker">Not an Issue</div>
            <h2>Mark this issue as not an issue</h2>
            <div className="font-mono correction-modal-doc">
              Doc {issue.docNo}{issue.lineItem ? ` · Line ${issue.lineItem}` : ''} · {getIssueTypeText(issue) || 'Issue'}
            </div>
          </div>
          <button className="issue-drawer-close" type="button" onClick={onClose} disabled={saving} aria-label="Close"><X size={16} /></button>
        </div>
        <p className="not-an-issue-hint">
          The issue is closed and the row counts as passed. Later runs will not raise it again.
          Correction Center records your name, the date and the reason, and the issue can be reopened from there with Undo.
          {Number(issue.taxImpact) ? ` Tax impact shown now: ${formatCurrency(Math.abs(Number(issue.taxImpact)))}.` : ''}
        </p>
        <label className="correction-field">
          <span>Reason (required)</span>
          <textarea value={reason} onChange={(event) => setReason(event.target.value)} autoFocus
            placeholder="e.g. Interest is below the ₹10,000 threshold for the year; no TDS is due" />
        </label>
        <div className="correction-modal-actions">
          <button className="btn btn-outline" type="button" onClick={onClose} disabled={saving}>Cancel</button>
          <button className="btn btn-primary" type="button" disabled={saving || !reason.trim()} onClick={() => onConfirm(reason.trim())}>
            <CircleSlash size={14} />{saving ? 'Saving…' : 'Mark as not an issue'}
          </button>
        </div>
      </div>
    </div>
  )
}
