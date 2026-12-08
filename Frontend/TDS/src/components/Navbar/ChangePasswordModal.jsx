import { useState } from 'react'
import { createPortal } from 'react-dom'
import toast from 'react-hot-toast'
import { X, Eye, EyeOff } from 'lucide-react'
import authService from '@/services/authService'
import { isValidPassword } from '@/utils/utils'
import { MESSAGES } from '@/utils/messages'

const EMPTY = { current: '', next: '', confirm: '' }

function validate(values) {
  const errors = {}
  if (!values.current) errors.current = 'Enter your current password.'
  if (!values.next) errors.next = 'Enter a new password.'
  else if (!isValidPassword(values.next)) errors.next = 'At least 8 characters, with a letter and a number.'
  else if (values.next === values.current) errors.next = 'Choose a password different from the current one.'
  if (!values.confirm) errors.confirm = 'Type the new password again.'
  else if (values.confirm !== values.next) errors.confirm = 'Passwords do not match.'
  return errors
}

export default function ChangePasswordModal({ onClose }) {
  const [values, setValues] = useState(EMPTY)
  const [errors, setErrors] = useState({})
  const [show, setShow] = useState(false)
  const [saving, setSaving] = useState(false)

  function change(key) {
    return (e) => {
      setValues((prev) => ({ ...prev, [key]: e.target.value }))
      setErrors((prev) => ({ ...prev, [key]: undefined }))
    }
  }

  async function handleSubmit(e) {
    e.preventDefault()
    const found = validate(values)
    setErrors(found)
    if (Object.keys(found).length) return
    setSaving(true)
    try {
      await authService.changePassword({ currentPassword: values.current, newPassword: values.next })
      toast.success(MESSAGES.PASSWORD_CHANGED)
      onClose()
    } catch (err) {
      // A wrong current password belongs next to that field; anything else as a toast.
      if (/current password/i.test(err.message || '')) setErrors({ current: err.message })
      else toast.error(err.message || MESSAGES.UNEXPECTED_ERROR)
    } finally {
      setSaving(false)
    }
  }

  const type = show ? 'text' : 'password'

  return createPortal(
    <div className="modal-overlay">
      <div className="settings-card modal-card" style={{ position: 'relative', width: 'min(400px, 100%)' }}>
        <button
          type="button"
          onClick={onClose}
          aria-label="Close"
          style={{ position: 'absolute', top: 12, right: 12, background: 'none', border: 'none', cursor: 'pointer' }}
        >
          <X size={16} />
        </button>
        <h3 className="settings-card-title">Change password</h3>

        <form onSubmit={handleSubmit} noValidate>
          <div className="settings-field-row">
            <label className="settings-field-label" htmlFor="cp-current">Current password</label>
            <input
              id="cp-current"
              type={type}
              className={`settings-input ${errors.current ? 'error' : ''}`}
              value={values.current}
              onChange={change('current')}
              autoComplete="current-password"
              autoFocus
            />
            {errors.current && <span className="form-error">{errors.current}</span>}
          </div>

          <div className="settings-field-row">
            <label className="settings-field-label" htmlFor="cp-new">New password</label>
            <input
              id="cp-new"
              type={type}
              className={`settings-input ${errors.next ? 'error' : ''}`}
              value={values.next}
              onChange={change('next')}
              autoComplete="new-password"
            />
            {errors.next && <span className="form-error">{errors.next}</span>}
          </div>

          <div className="settings-field-row">
            <label className="settings-field-label" htmlFor="cp-confirm">Confirm new password</label>
            <input
              id="cp-confirm"
              type={type}
              className={`settings-input ${errors.confirm ? 'error' : ''}`}
              value={values.confirm}
              onChange={change('confirm')}
              autoComplete="new-password"
            />
            {errors.confirm && <span className="form-error">{errors.confirm}</span>}
          </div>

          <button
            type="button"
            className="btn btn-outline btn-sm"
            style={{ marginTop: 2 }}
            onClick={() => setShow((s) => !s)}
          >
            {show ? <EyeOff size={13} /> : <Eye size={13} />}{show ? 'Hide passwords' : 'Show passwords'}
          </button>

          <p style={{ fontSize: 11, color: 'var(--color-text-muted)', marginTop: 10 }}>
            At least 8 characters, with a letter and a number. You stay signed in on this browser.
          </p>

          <div className="modal-actions">
            <button type="submit" className="btn btn-primary" disabled={saving}>
              {saving ? 'Saving…' : 'Change password'}
            </button>
            <button type="button" className="btn btn-outline" onClick={onClose} disabled={saving}>Cancel</button>
          </div>
        </form>
      </div>
    </div>,
    document.body,
  )
}
