import { useEffect, useState } from 'react'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import toast from 'react-hot-toast'
import { Eye, EyeOff, AlertCircle } from 'lucide-react'
import { useAuth } from '@/context/AuthContext'
import { isValidEmail } from '@/utils/utils'
import { MESSAGES } from '@/utils/messages'
import mahindraLogo from '@/assets/mahindra-logo.png'
import './Login.css'

function validate(values) {
  const errors = {}
  if (!values.email.trim()) errors.email = 'Email is required.'
  else if (!isValidEmail(values.email)) errors.email = 'Enter a valid email address.'
  if (!values.password) errors.password = 'Password is required.'
  return errors
}

export default function Login() {
  const { login, isLoading, error: authError } = useAuth()
  const location = useLocation()
  const navigate = useNavigate()
  const reason = new URLSearchParams(location.search).get('reason')
  const sessionExpired = reason === 'session_expired'

  // Sign-out reloads the page (to empty everything held in memory), so its
  // message is shown here; the reason is then dropped from the address.
  useEffect(() => {
    if (reason !== 'signed_out') return
    toast.success(MESSAGES.LOGOUT_SUCCESS, { id: 'signed-out' })
    navigate('/login', { replace: true })
  }, [reason, navigate])

  const [values, setValues] = useState({ email: '', password: '', rememberMe: true })
  const [errors, setErrors] = useState({})
  const [touched, setTouched] = useState({})
  const [showPw, setShowPw] = useState(false)

  function handleChange(field, value) {
    setValues((v) => ({ ...v, [field]: value }))
    if (touched[field]) {
      const errs = validate({ ...values, [field]: value })
      setErrors((e) => ({ ...e, [field]: errs[field] }))
    }
  }

  function handleBlur(field) {
    setTouched((t) => ({ ...t, [field]: true }))
    const errs = validate(values)
    setErrors((e) => ({ ...e, [field]: errs[field] }))
  }

  async function handleSubmit(e) {
    e.preventDefault()
    setTouched({ email: true, password: true })
    const errs = validate(values)
    setErrors(errs)
    if (Object.keys(errs).length > 0) return
    await login(values)
  }

  return (
    <div className="auth-page">
      <div className="auth-side-panel">
        <div className="auth-brand">
          <div className="auth-brand-logo-card">
            <img src={mahindraLogo} alt="Mahindra" className="auth-brand-logo" />
          </div>
          <h2 className="auth-brand-name">TDS Intelligence</h2>
          <p className="auth-brand-sub">Compliance Platform</p>
        </div>
        <div className="auth-features">
          {['Automated TDS deduction detection', 'LDC certificate limit monitoring', 'Correction workflow management', 'Audit-ready compliance reports'].map((f) => (
            <div key={f} className="auth-feature-item">
              <div className="auth-feature-dot" />
              <span>{f}</span>
            </div>
          ))}
        </div>
        <div className="auth-tagline">
          "Compliance made simple,<br />accuracy made certain."
        </div>
      </div>

      <div className="auth-form-panel">
        <div className="auth-form-box">
          <h1 className="auth-form-title">Sign in</h1>
          <p className="auth-form-sub">Welcome back — sign in to your compliance workspace.</p>

          {sessionExpired && (
            <div className="auth-alert auth-alert--warning">
              <AlertCircle size={15} />
              <span>Your session expired. Please sign in again.</span>
            </div>
          )}

          {authError && !sessionExpired && (
            <div className="auth-alert auth-alert--error">
              <AlertCircle size={15} />
              <span>{authError}</span>
            </div>
          )}

          <form onSubmit={handleSubmit} noValidate className="auth-form">
            <div className="form-field">
              <label className="form-label">Work email</label>
              <input
                type="email"
                className={`form-input ${errors.email ? 'error' : ''}`}
                placeholder="you@company.com"
                value={values.email}
                onChange={(e) => handleChange('email', e.target.value)}
                onBlur={() => handleBlur('email')}
                autoComplete="email"
                autoFocus
              />
              {errors.email && <span className="form-error">{errors.email}</span>}
            </div>

            <div className="form-field">
              <div className="form-label-row">
                <label className="form-label">Password</label>
                <Link to="/forgot-password" className="form-link">Forgot password?</Link>
              </div>
              <div className="form-pw-wrapper">
                <input
                  type={showPw ? 'text' : 'password'}
                  className={`form-input form-input--pw ${errors.password ? 'error' : ''}`}
                  placeholder="••••••••••••"
                  value={values.password}
                  onChange={(e) => handleChange('password', e.target.value)}
                  onBlur={() => handleBlur('password')}
                  autoComplete="current-password"
                />
                <button type="button" className="form-pw-toggle" onClick={() => setShowPw(!showPw)}>
                  {showPw ? <EyeOff size={15} /> : <Eye size={15} />}
                </button>
              </div>
              {errors.password && <span className="form-error">{errors.password}</span>}
            </div>

            <label className="form-checkbox-label">
              <input
                type="checkbox"
                checked={values.rememberMe}
                onChange={(e) => handleChange('rememberMe', e.target.checked)}
                className="form-checkbox"
              />
              {/* Checked: the sign-in survives closing the browser (until it expires, 8 h by default). */}
              <span>Keep me signed in on this browser</span>
            </label>

            <button type="submit" className="auth-submit-btn" disabled={isLoading}>
              {isLoading ? <span className="auth-spinner" /> : null}
              {isLoading ? 'Signing in…' : 'Sign In'}
            </button>
          </form>

          <p className="auth-footer-text">
            Don't have an account? Contact your administrator to get one created.
          </p>
        </div>
      </div>
    </div>
  )
}
