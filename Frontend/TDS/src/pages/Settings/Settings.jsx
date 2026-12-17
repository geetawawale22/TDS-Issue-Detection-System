import { useEffect, useRef, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import Breadcrumb from '@/components/Common/Breadcrumb'
import toast from 'react-hot-toast'
import { Users, ShieldCheck, Plus, X, Pencil, Search, RotateCcw, Trash2, Plug, Link2, Copy } from 'lucide-react'
import StatusBadge from '@/components/Common/StatusBadge'
import { useAuth } from '@/context/AuthContext'
import adminService from '@/services/adminService'
import { initials, capitalize, isValidEmail } from '@/utils/utils'
import { MESSAGES } from '@/utils/messages'
import SearchInput from '@/components/Common/SearchInput'
import '@/components/Common/Common.css'
import './Settings.css'
import SapDataApiPanel from './SapDataApiPanel'

const ALL_TABS = [
  { id: 'users',        label: 'Users',        icon: Users },
  { id: 'roles',        label: 'Roles',        icon: ShieldCheck },
  { id: 'sapApi',       label: 'SAP Data API', icon: Plug },
]

const ROLE_DESCRIPTIONS = {
  admin:      'Full access — manage users, assign company-code access, and see every module.',
  accountant: 'Can view dashboards, issues, and reports only for the company codes they\u2019ve been assigned.',
}

export default function Settings() {
  const { user } = useAuth()
  const isAdmin = user?.role === 'admin'
  // Accountants only pull SAP data (for their own company codes).
  const TABS = isAdmin ? ALL_TABS : ALL_TABS.filter((t) => t.id === 'sapApi')

  // A link can open a tab directly, e.g. /settings?tab=sapApi from TDS Analysis.
  // Picking a tab writes it to the URL too, so a refresh stays on that tab.
  const [searchParams, setSearchParams] = useSearchParams()
  const requestedTab = searchParams.get('tab')
  const [activeTab, setActiveTabState] = useState(
    TABS.some((t) => t.id === requestedTab) ? requestedTab : (isAdmin ? 'users' : 'sapApi'),
  )
  const setActiveTab = (id) => {
    setActiveTabState(id)
    setSearchParams((params) => {
      const next = new URLSearchParams(params)
      next.set('tab', id)
      return next
    }, { replace: true })
  }

  // --- Real backend-driven user management state ---
  const [users, setUsers] = useState([])
  const [usersLoading, setUsersLoading] = useState(false)
  const [usersError, setUsersError] = useState(null)
  const [showCreateModal, setShowCreateModal] = useState(false)
  const [editingUser, setEditingUser] = useState(null)
  const [deletingUser, setDeletingUser] = useState(null)
  // Set-password link for the admin to copy: { name, email, url, expiresInHours, emailFailed }
  const [inviteLink, setInviteLink] = useState(null)
  const [busyUserId, setBusyUserId] = useState(null)
  const [userSearch, setUserSearch] = useState('')
  const [userStatusFilter, setUserStatusFilter] = useState('all')

  const filteredUsers = users.filter((u) => {
    const q = userSearch.trim().toLowerCase()
    if (q && !u.full_name.toLowerCase().includes(q) && !u.email.toLowerCase().includes(q)) return false
    if (userStatusFilter === 'active' && !u.is_active) return false
    if (userStatusFilter === 'deactivated' && u.is_active) return false
    return true
  })

  async function loadUsers() {
    if (!isAdmin) return
    setUsersLoading(true)
    setUsersError(null)
    try {
      const data = await adminService.listUsers()
      setUsers(data)
    } catch (err) {
      setUsersError(err.message)
    } finally {
      setUsersLoading(false)
    }
  }

  useEffect(() => {
    if (activeTab === 'users' || activeTab === 'roles') loadUsers()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeTab])

  async function handleCreateUser({ company_codes, ...payload }) {
    try {
      const created = await adminService.createUser(payload)

      // Company codes aren't part of user creation itself — they're granted
      // via the existing assign-company-code endpoint right after. Admins
      // implicitly have access to every code, so nothing to assign there.
      if (payload.role !== 'admin' && company_codes?.length) {
        const results = await Promise.allSettled(
          company_codes.map((code) => adminService.assignCompanyCode(created.id, code))
        )
        const failed = results.filter((r) => r.status === 'rejected').length
        if (failed > 0) {
          toast.error(`User created, but ${failed} of ${company_codes.length} company code(s) could not be assigned.`)
        }
      }

      if (created.invite_email_sent === false) {
        // Email broken: show the link so the admin can send it by hand.
        setInviteLink({
          name: created.full_name, email: created.email, url: created.invite_url, emailFailed: true,
        })
      } else {
        toast.success(MESSAGES.USER_CREATED)
      }
      setShowCreateModal(false)
      loadUsers()
      return true
    } catch (err) {
      toast.error(err.message || MESSAGES.UNEXPECTED_ERROR)
      return false
    }
  }

  async function handleToggleActive(u) {
    setBusyUserId(u.id)
    try {
      if (u.is_active) {
        await adminService.deactivateUser(u.id)
      } else {
        await adminService.activateUser(u.id)
      }
      toast.success(MESSAGES.ACTIVATION_UPDATED(u.full_name, !u.is_active))
      loadUsers()
    } catch (err) {
      toast.error(err.message || MESSAGES.UNEXPECTED_ERROR)
    } finally {
      setBusyUserId(null)
    }
  }

  async function handleGetInviteLink(u) {
    setBusyUserId(u.id)
    try {
      const data = await adminService.getInviteLink(u.id)
      setInviteLink({
        name: u.full_name, email: u.email, url: data.invite_url, expiresInHours: data.expires_in_hours, emailFailed: false,
      })
    } catch (err) {
      toast.error(err.message || MESSAGES.UNEXPECTED_ERROR)
    } finally {
      setBusyUserId(null)
    }
  }

  async function handleDeleteUser(u) {
    setDeletingUser(null)
    setBusyUserId(u.id)
    try {
      await adminService.deleteUser(u.id)
      toast.success(MESSAGES.USER_DELETED(u.full_name))
      loadUsers()
    } catch (err) {
      toast.error(err.message || MESSAGES.UNEXPECTED_ERROR)
    } finally {
      setBusyUserId(null)
    }
  }

  async function handleUpdateUser(userId, payload) {
    try {
      await adminService.updateUser(userId, payload)
      toast.success(MESSAGES.USER_UPDATED)
      setEditingUser(null)
      loadUsers()
      return true
    } catch (err) {
      toast.error(err.message || MESSAGES.UNEXPECTED_ERROR)
      return false
    }
  }

  async function handleToggleCompanyCode(u, code) {
    setBusyUserId(u.id)
    try {
      if (u.company_codes.includes(code)) {
        await adminService.revokeCompanyCode(u.id, code)
      } else {
        await adminService.assignCompanyCode(u.id, code)
      }
      toast.success(MESSAGES.COMPANY_CODE_UPDATED)
      loadUsers()
    } catch (err) {
      toast.error(err.message || MESSAGES.UNEXPECTED_ERROR)
    } finally {
      setBusyUserId(null)
    }
  }

  return (
    <div>
      <div className="page-header">
        <div>
          <Breadcrumb current="Settings" />
          <h1 className="page-title">Settings</h1>
        </div>
      </div>

      {/* Tabs */}
      <div className="settings-tabs">
        {TABS.map(({ id, label, icon: Icon }) => (
          <button
            key={id}
            className={`settings-tab ${activeTab === id ? 'active' : ''}`}
            onClick={() => setActiveTab(id)}
          >
            <Icon size={13} />{label}
          </button>
        ))}
      </div>

      {/* Tab content */}
      <div className="settings-content">
        {activeTab === 'users' && isAdmin && (
          <div className="table-card settings-users-card">
            <div className="table-card-header">
              <div className="table-card-title">User Management</div>
              <button className="btn btn-primary btn-sm" onClick={() => setShowCreateModal(true)}>
                <Plus size={12} />Add User
              </button>
            </div>

            <div className="settings-users-toolbar">
              <div className="filter-bar-label"><Search size={13} />Search</div>
              <SearchInput
                value={userSearch}
                onChange={setUserSearch}
                placeholder="Search name or email…"
              />
              <select
                className="filter-select settings-users-status"
                value={userStatusFilter}
                onChange={(e) => setUserStatusFilter(e.target.value)}
                aria-label="Filter by status"
              >
                <option value="all">All Statuses</option>
                <option value="active">Active</option>
                <option value="deactivated">Deactivated</option>
              </select>
              {(userSearch || userStatusFilter !== 'all') && (
                <button
                  className="filter-reset-btn"
                  onClick={() => { setUserSearch(''); setUserStatusFilter('all') }}
                >
                  <RotateCcw size={12} />Reset
                </button>
              )}
            </div>

            {usersLoading && <div style={{ padding: 16, fontSize: 12.5, color: 'var(--color-text-muted)' }}>Loading users…</div>}
            {usersError && <div style={{ padding: 16, fontSize: 12.5, color: 'var(--color-danger)' }}>{usersError}</div>}

            {!usersLoading && !usersError && filteredUsers.length === 0 && (
              <div style={{ padding: 16, fontSize: 12.5, color: 'var(--color-text-muted)' }}>No users match your search or filter.</div>
            )}

            {!usersLoading && !usersError && filteredUsers.length > 0 && (
              <div className="data-table-wrapper">
                <table className="data-table settings-users-table">
                  <thead>
                    <tr>
                      <th>User</th>
                      <th className="settings-users-role-col">Role</th>
                      <th>Company codes</th>
                      <th>Status</th>
                      <th className="settings-users-actions-col">Actions</th>
                    </tr>
                  </thead>
                  <tbody>
                    {filteredUsers.map((u) => (
                      <tr key={u.id}>
                        <td>
                          <div className="settings-user-cell">
                            <div className="settings-user-avatar">{initials(u.full_name)}</div>
                            <div className="settings-user-info">
                              <div className="settings-user-name">{u.full_name}</div>
                              <div className="settings-user-email" title={u.email}>{u.email}</div>
                              <div className="settings-user-role-inline">{capitalize(u.role)}</div>
                            </div>
                          </div>
                        </td>
                        <td className="settings-user-role settings-users-role-col">{capitalize(u.role)}</td>
                        <td className="settings-users-codes-cell">
                          {/* Company code chips — click to grant/revoke directly; admins implicitly have all */}
                          {u.role === 'admin' ? (
                            <span className="settings-user-all-codes" title="Admins have access to all company codes">
                              All company codes
                            </span>
                          ) : (
                            <div className="settings-user-codes">
                              {adminService.VALID_COMPANY_CODES.map((code) => {
                                const has = u.company_codes.includes(code)
                                return (
                                  <button
                                    key={code}
                                    type="button"
                                    disabled={busyUserId === u.id}
                                    onClick={() => handleToggleCompanyCode(u, code)}
                                    title={has ? `Revoke ${code}` : `Grant ${code}`}
                                    aria-pressed={has}
                                    className={`company-code-badge company-code-badge--toggle ${has ? 'is-granted' : ''}`}
                                  >
                                    {code}
                                  </button>
                                )
                              })}
                            </div>
                          )}
                        </td>
                        <td className="settings-users-status-cell">
                          {u.invite_pending ? (
                            <StatusBadge label="Invite pending" tone="info" />
                          ) : (
                            <StatusBadge label={u.is_active ? 'Active' : 'Deactivated'} tone={u.is_active ? 'success' : 'warning'} />
                          )}
                        </td>
                        <td className="settings-users-actions-col">
                          <div className="settings-user-actions">
                            {u.invite_pending && (
                              <button
                                className="btn btn-outline btn-sm"
                                title="Get a set-password link to send to this user"
                                aria-label={`Invite link for ${u.full_name}`}
                                disabled={busyUserId === u.id}
                                onClick={() => handleGetInviteLink(u)}
                              >
                                <Link2 size={12} /><span className="settings-btn-label">Invite link</span>
                              </button>
                            )}
                            <button
                              className="btn btn-outline btn-sm settings-user-toggle-btn"
                              disabled={busyUserId === u.id}
                              onClick={() => handleToggleActive(u)}
                            >
                              {u.is_active ? 'Deactivate' : 'Activate'}
                            </button>
                            <button
                              className="btn btn-icon btn-sm"
                              title="Edit user"
                              aria-label={`Edit ${u.full_name}`}
                              disabled={busyUserId === u.id}
                              onClick={() => setEditingUser(u)}
                            >
                              <Pencil size={13} />
                            </button>
                            <button
                              className="btn btn-icon btn-sm"
                              title="Delete user"
                              aria-label={`Delete ${u.full_name}`}
                              disabled={busyUserId === u.id}
                              onClick={() => setDeletingUser(u)}
                              style={{ color: 'var(--color-danger)' }}
                            >
                              <Trash2 size={13} />
                            </button>
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        )}

        {activeTab === 'roles' && isAdmin && (
          <div className="settings-roles-grid">
            {['admin', 'accountant'].map((roleId) => {
              const count = users.filter((u) => u.role === roleId).length
              return (
                <div key={roleId} className="settings-card">
                  <h4 className="settings-card-title" style={{ fontSize: 13 }}>{capitalize(roleId)}</h4>
                  <p style={{ fontSize: 12, color: 'var(--color-text-muted)', lineHeight: 1.6, flex: 1 }}>
                    {ROLE_DESCRIPTIONS[roleId]}
                  </p>
                  <div className="settings-role-footer">
                    <span style={{ fontSize: 11.5, color: 'var(--color-text-muted)' }}>{count} user{count === 1 ? '' : 's'}</span>
                  </div>
                </div>
              )
            })}
          </div>
        )}

        {activeTab === 'sapApi' && <SapDataApiPanel />}

      </div>

      {showCreateModal && (
        <CreateUserModal onClose={() => setShowCreateModal(false)} onSubmit={handleCreateUser} />
      )}

      {editingUser && (
        <EditUserModal
          user={editingUser}
          onClose={() => setEditingUser(null)}
          onSubmit={(payload) => handleUpdateUser(editingUser.id, payload)}
        />
      )}

      {inviteLink && <InviteLinkModal invite={inviteLink} onClose={() => setInviteLink(null)} />}

      {/* Same dialog style as Logout, instead of the browser's own confirm box. */}
      {deletingUser && (
        <div className="modal-overlay">
          <div className="settings-card modal-card" style={{ width: 'min(380px, 100%)' }} role="alertdialog" aria-labelledby="delete-user-title">
            <h3 className="settings-card-title" id="delete-user-title">Delete user</h3>
            <p style={{ fontSize: 12.5, color: 'var(--color-text-muted)', margin: '4px 0 0', lineHeight: 1.5 }}>
              Delete <strong style={{ color: 'var(--color-text)' }}>{deletingUser.full_name}</strong> ({deletingUser.email})?
              This permanently removes their account and cannot be undone.
            </p>
            <div className="modal-actions">
              <button type="button" className="btn btn-outline" onClick={() => setDeletingUser(null)}>
                Cancel
              </button>
              <button type="button" className="btn btn-danger" onClick={() => handleDeleteUser(deletingUser)}>
                <Trash2 size={14} />Delete
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}

function InviteLinkModal({ invite, onClose }) {
  const inputRef = useRef(null)

  async function handleCopy() {
    try {
      // The Clipboard API exists only on HTTPS or localhost; a UAT server on
      // plain http falls back to the older copy command on the selected text.
      if (navigator.clipboard && window.isSecureContext) {
        await navigator.clipboard.writeText(invite.url)
      } else {
        inputRef.current?.select()
        if (!document.execCommand('copy')) throw new Error('copy failed')
      }
      toast.success(MESSAGES.INVITE_LINK_COPIED)
    } catch {
      inputRef.current?.select()
      toast.error(MESSAGES.INVITE_LINK_COPY_FAILED)
    }
  }

  return (
    <div className="modal-overlay">
      <div className="settings-card modal-card" style={{ width: 'min(520px, 100%)' }} role="dialog" aria-labelledby="invite-link-title">
        <h3 className="settings-card-title" id="invite-link-title">Invite link</h3>
        <p style={{ fontSize: 12.5, color: 'var(--color-text-muted)', margin: '4px 0 10px', lineHeight: 1.5 }}>
          {invite.emailFailed && <>{MESSAGES.INVITE_EMAIL_FAILED}<br /></>}
          Send this link to <strong style={{ color: 'var(--color-text)' }}>{invite.name}</strong> ({invite.email}) so
          they can set their password. It works once{invite.expiresInHours ? ` and expires in ${invite.expiresInHours} hours` : ''}.
          Anyone with the link can set the password, so send it only to this user.
        </p>
        <input
          ref={inputRef}
          className="settings-input"
          readOnly
          value={invite.url}
          onFocus={(e) => e.target.select()}
          style={{ width: '100%', fontFamily: 'monospace', fontSize: 11.5 }}
          aria-label="Invite link"
        />
        <div className="modal-actions">
          <button type="button" className="btn btn-primary" onClick={handleCopy}>
            <Copy size={14} />Copy link
          </button>
          <button type="button" className="btn btn-outline" onClick={onClose}>Close</button>
        </div>
      </div>
    </div>
  )
}

function validateNewUser(values) {
  const errors = {}
  if (!values.full_name.trim()) errors.full_name = 'Full name is required.'
  if (!values.username.trim()) errors.username = 'Username is required.'
  else if (/\s/.test(values.username)) errors.username = 'Username cannot contain spaces.'
  if (!values.email.trim()) errors.email = 'Email is required.'
  else if (!isValidEmail(values.email)) errors.email = 'Enter a valid email address.'
  if (values.role !== 'admin' && values.company_codes.length === 0) {
    errors.company_codes = 'Select at least one company code.'
  }
  return errors
}

function CompanyCodeCheckboxes({ selected, onToggle, disabled }) {
  return (
    <div className="company-code-options">
      {adminService.VALID_COMPANY_CODES.map((code) => (
        <label key={code} className="company-code-option">
          <input
            type="checkbox"
            checked={disabled || selected.includes(code)}
            disabled={disabled}
            onChange={() => onToggle(code)}
          />
          {code}
        </label>
      ))}
    </div>
  )
}

function CreateUserModal({ onClose, onSubmit }) {
  const [values, setValues] = useState({ full_name: '', username: '', email: '', role: 'accountant', company_codes: [] })
  const [errors, setErrors] = useState({})
  const [touched, setTouched] = useState({})
  const [submitting, setSubmitting] = useState(false)

  function handleChange(field, value) {
    const next = { ...values, [field]: value }
    setValues(next)
    if (touched[field]) setErrors((e) => ({ ...e, [field]: validateNewUser(next)[field] }))
  }

  function toggleCompanyCode(code) {
    const next = {
      ...values,
      company_codes: values.company_codes.includes(code)
        ? values.company_codes.filter((c) => c !== code)
        : [...values.company_codes, code],
    }
    setValues(next)
    if (touched.company_codes) setErrors((e) => ({ ...e, company_codes: validateNewUser(next).company_codes }))
  }

  function handleBlur(field) {
    setTouched((t) => ({ ...t, [field]: true }))
    setErrors(validateNewUser(values))
  }

  async function handleSubmit(e) {
    e.preventDefault()
    setTouched({ full_name: true, username: true, email: true, company_codes: true })
    const errs = validateNewUser(values)
    setErrors(errs)
    if (Object.keys(errs).length > 0) {
      toast.error(MESSAGES.VALIDATION_ERROR)
      return
    }
    setSubmitting(true)
    const ok = await onSubmit(values)
    setSubmitting(false)
    if (!ok) return
  }

  return (
    <div className="modal-overlay">
      <div className="settings-card modal-card" style={{ position: 'relative' }}>
        <button
          onClick={onClose}
          style={{ position: 'absolute', top: 12, right: 12, background: 'none', border: 'none', cursor: 'pointer' }}
        >
          <X size={16} />
        </button>
        <h3 className="settings-card-title">Add User</h3>
        <form onSubmit={handleSubmit} noValidate>
          <div className="settings-field-row">
            <label className="settings-field-label">Full name</label>
            <input
              className={`settings-input ${errors.full_name ? 'error' : ''}`}
              value={values.full_name}
              onChange={(e) => handleChange('full_name', e.target.value)}
              onBlur={() => handleBlur('full_name')}
            />
            {errors.full_name && <span className="form-error">{errors.full_name}</span>}
          </div>
          <div className="settings-field-row">
            <label className="settings-field-label">Username</label>
            <input
              className={`settings-input ${errors.username ? 'error' : ''}`}
              value={values.username}
              onChange={(e) => handleChange('username', e.target.value)}
              onBlur={() => handleBlur('username')}
            />
            {errors.username && <span className="form-error">{errors.username}</span>}
          </div>
          <div className="settings-field-row">
            <label className="settings-field-label">Email</label>
            <input
              type="email" className={`settings-input ${errors.email ? 'error' : ''}`}
              value={values.email}
              onChange={(e) => handleChange('email', e.target.value)}
              onBlur={() => handleBlur('email')}
            />
            {errors.email && <span className="form-error">{errors.email}</span>}
          </div>
          <div className="settings-field-row">
            <label className="settings-field-label">Role</label>
            <select
              className="filter-select"
              value={values.role}
              onChange={(e) => handleChange('role', e.target.value)}
            >
              <option value="accountant">Accountant</option>
              <option value="admin">Admin</option>
            </select>
          </div>
          <div className="settings-field-row">
            <label className="settings-field-label">Company code{values.role === 'admin' ? '' : ' *'}</label>
            <div style={{ flex: 1 }}>
              {values.role === 'admin' ? (
                <span style={{ fontSize: 11.5, color: 'var(--color-text-muted)' }}>Admins have access to all company codes.</span>
              ) : (
                <>
                  <CompanyCodeCheckboxes selected={values.company_codes} onToggle={toggleCompanyCode} />
                  {errors.company_codes && <span className="form-error">{errors.company_codes}</span>}
                </>
              )}
            </div>
          </div>
          <div className="modal-actions">
            <button type="submit" className="btn btn-primary" disabled={submitting}>
              {submitting ? 'Creating…' : 'Create User'}
            </button>
            <button type="button" className="btn btn-outline" onClick={onClose}>Cancel</button>
          </div>
        </form>
      </div>
    </div>
  )
}

function validateEditUser(values) {
  const errors = {}
  if (!values.full_name.trim()) errors.full_name = 'Full name is required.'
  if (!values.email.trim()) errors.email = 'Email is required.'
  else if (!isValidEmail(values.email)) errors.email = 'Enter a valid email address.'
  return errors
}

function EditUserModal({ user: u, onClose, onSubmit }) {
  const [values, setValues] = useState({ full_name: u.full_name, email: u.email, role: u.role })
  const [errors, setErrors] = useState({})
  const [touched, setTouched] = useState({})
  const [submitting, setSubmitting] = useState(false)

  function handleChange(field, value) {
    const next = { ...values, [field]: value }
    setValues(next)
    if (touched[field]) setErrors((e) => ({ ...e, [field]: validateEditUser(next)[field] }))
  }

  function handleBlur(field) {
    setTouched((t) => ({ ...t, [field]: true }))
    setErrors(validateEditUser(values))
  }

  async function handleSubmit(e) {
    e.preventDefault()
    setTouched({ full_name: true, email: true })
    const errs = validateEditUser(values)
    setErrors(errs)
    if (Object.keys(errs).length > 0) {
      toast.error(MESSAGES.VALIDATION_ERROR)
      return
    }
    setSubmitting(true)
    const ok = await onSubmit(values)
    setSubmitting(false)
    if (!ok) return
  }

  return (
    <div className="modal-overlay">
      <div className="settings-card modal-card" style={{ position: 'relative' }}>
        <button
          onClick={onClose}
          style={{ position: 'absolute', top: 12, right: 12, background: 'none', border: 'none', cursor: 'pointer' }}
        >
          <X size={16} />
        </button>
        <h3 className="settings-card-title">Edit User</h3>
        <form onSubmit={handleSubmit} noValidate>
          <div className="settings-field-row">
            <label className="settings-field-label">Full name</label>
            <input
              className={`settings-input ${errors.full_name ? 'error' : ''}`}
              value={values.full_name}
              onChange={(e) => handleChange('full_name', e.target.value)}
              onBlur={() => handleBlur('full_name')}
            />
            {errors.full_name && <span className="form-error">{errors.full_name}</span>}
          </div>
          <div className="settings-field-row">
            <label className="settings-field-label">Email</label>
            <input
              type="email" className={`settings-input ${errors.email ? 'error' : ''}`}
              value={values.email}
              onChange={(e) => handleChange('email', e.target.value)}
              onBlur={() => handleBlur('email')}
            />
            {errors.email && <span className="form-error">{errors.email}</span>}
          </div>
          <div className="settings-field-row">
            <label className="settings-field-label">Role</label>
            <select
              className="filter-select"
              value={values.role}
              onChange={(e) => handleChange('role', e.target.value)}
            >
              <option value="accountant">Accountant</option>
              <option value="admin">Admin</option>
            </select>
          </div>
          <p style={{ fontSize: 11, color: 'var(--color-text-muted)', marginTop: 4 }}>
            Company code access and active status are managed from the user row directly.
          </p>
          <div className="modal-actions">
            <button type="submit" className="btn btn-primary" disabled={submitting}>
              {submitting ? 'Saving…' : 'Save Changes'}
            </button>
            <button type="button" className="btn btn-outline" onClick={onClose}>Cancel</button>
          </div>
        </form>
      </div>
    </div>
  )
}
