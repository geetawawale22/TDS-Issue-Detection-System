import { createContext, useCallback, useContext, useEffect, useRef } from 'react'
import { useNavigate } from 'react-router-dom'
import toast from 'react-hot-toast'
import { useDispatch, useSelector } from 'react-redux'
import { setCredentials, clearCredentials, setAuthLoading, setAuthError, updateUser } from '@/redux/slices/authSlice'
import {
  setAvailableCompanyCodes, setSelectedCompanyCode, clearCompanyCodes, defaultCompanyCode,
} from '@/redux/slices/appSlice'
import { clearUpload } from '@/redux/slices/issuesSlice'
import authService, { persistSession, clearSession, tokenTtlMs, updateStoredUser } from '@/services/authService'
import { clearUserData, readDataOwner, writeDataOwner } from '@/utils/clearUserData'
import { MESSAGES } from '@/utils/messages'

const AuthContext = createContext(null)

export function AuthProvider({ children }) {
  const dispatch  = useDispatch()
  const navigate  = useNavigate()
  const authState = useSelector((s) => s.auth)
  const logoutTimerRef = useRef(null)

  const scheduleAutoLogout = useCallback((token) => {
    if (logoutTimerRef.current) clearTimeout(logoutTimerRef.current)
    const ttl = tokenTtlMs(token)
    if (ttl <= 0) { handleAutoLogout(); return }
    logoutTimerRef.current = setTimeout(handleAutoLogout, ttl)
  }, []) // eslint-disable-line

  function handleAutoLogout() {
    clearSession()
    dispatch(clearCredentials())
    dispatch(clearCompanyCodes())
    toast.error(MESSAGES.SESSION_EXPIRED, { duration: 5000 })
    navigate('/login?reason=session_expired', { replace: true })
  }

  useEffect(() => {
    if (authState.token) scheduleAutoLogout(authState.token)
    return () => { if (logoutTimerRef.current) clearTimeout(logoutTimerRef.current) }
  }, [authState.token, scheduleAutoLogout])

  // On opening the app with a saved session: an accountant's company codes as
  // granted now (an admin may have changed them), so a refresh picks them up.
  // Login loads them itself.
  useEffect(() => {
    if (!authState.token || !authState.user || authState.user.role === 'admin') return
    let cancelled = false
    authService.getMe()
      .then((me) => {
        if (cancelled) return
        const companyCodes = me.company_codes ?? []
        dispatch(updateUser({ companyCodes }))
        updateStoredUser({ companyCodes })
        dispatch(setAvailableCompanyCodes(companyCodes))
      })
      .catch(() => {}) // keep the saved codes; the server still limits the data
    return () => { cancelled = true }
  }, []) // eslint-disable-line react-hooks/exhaustive-deps

  const login = useCallback(async (payload) => {
    dispatch(setAuthLoading(true))
    try {
      const { token, user: loginUser } = await authService.login(payload)
      const rememberMe = payload.rememberMe ?? false
      // Data another user left in this browser (e.g. after his session
      // expired) is cleared before anything is shown.
      const owner = String(loginUser.id ?? loginUser.email)
      const previousOwner = readDataOwner()
      // Another user's session ran in this page: reload afterwards so none of
      // his data stays in memory either.
      const reloadAfterLogin = Boolean(previousOwner) && previousOwner !== owner
      if (previousOwner !== owner) {
        await clearUserData()
        // Data from before owners were recorded: drop the copy held in memory.
        if (!previousOwner) dispatch(clearUpload())
      }
      // Saved first: api.js sends the saved token, which getMe() needs.
      persistSession(token, loginUser, rememberMe)
      let user = loginUser
      if (loginUser.role !== 'admin') {
        try {
          const me = await authService.getMe()
          user = { ...loginUser, companyCodes: me.company_codes ?? [] }
        } catch {
          clearSession()
          throw new Error('Signed in, but your company codes could not be loaded. Please try again.')
        }
        persistSession(token, user, rememberMe)
      }
      writeDataOwner(owner)
      if (reloadAfterLogin) {
        window.location.replace('/dashboard')
        return
      }
      dispatch(setCredentials({ token, user }))
      // Admin: all company codes. Accountant: his one code, or all of his codes.
      dispatch(setAvailableCompanyCodes(user.companyCodes ?? []))
      dispatch(setSelectedCompanyCode(defaultCompanyCode(user.companyCodes ?? [])))
      scheduleAutoLogout(token)
      toast.success(MESSAGES.LOGIN_SUCCESS(user.name), { duration: 3000 })
      navigate('/dashboard', { replace: true })
    } catch (err) {
      const message = err instanceof Error ? err.message : 'Login failed.'
      dispatch(setAuthError(message))
      toast.error(message)
    }
  }, [dispatch, navigate, scheduleAutoLogout])

  const forgotPassword = useCallback(async (payload) => {
    dispatch(setAuthLoading(true))
    try {
      const { message } = await authService.forgotPassword(payload)
      dispatch(setAuthLoading(false))
      toast.success(message || MESSAGES.EMAIL_SENT)
      return true
    } catch (err) {
      const message = err instanceof Error ? err.message : 'Request failed.'
      dispatch(setAuthError(message))
      toast.error(message)
      return false
    }
  }, [dispatch])

  const resetPassword = useCallback(async (payload) => {
    dispatch(setAuthLoading(true))
    try {
      const { message } = await authService.resetPassword(payload)
      dispatch(setAuthLoading(false))
      toast.success(message || MESSAGES.PASSWORD_CHANGED)
      navigate('/login', { replace: true })
    } catch (err) {
      const message = err instanceof Error ? err.message : 'Reset failed.'
      dispatch(setAuthError(message))
      toast.error(message)
    }
  }, [dispatch, navigate])

  const setPassword = useCallback(async (payload) => {
    dispatch(setAuthLoading(true))
    try {
      const { message } = await authService.setPassword(payload)
      dispatch(setAuthLoading(false))
      toast.success(message || MESSAGES.PASSWORD_SET)
      navigate('/login', { replace: true })
    } catch (err) {
      const message = err instanceof Error ? err.message : 'Could not set password.'
      dispatch(setAuthError(message))
      toast.error(message)
    }
  }, [dispatch, navigate])

  const logout = useCallback(async () => {
    if (logoutTimerRef.current) clearTimeout(logoutTimerRef.current)
    await authService.logout()
    // Nothing of this user's work stays in the browser: stored copies are
    // removed, and a full reload empties what is held in memory (Redux,
    // page caches, the API cache, a SAP job being followed).
    await clearUserData()
    clearSession()
    window.location.replace('/login?reason=signed_out')
  }, [])

  return (
    <AuthContext.Provider value={{
      user: authState.user, token: authState.token,
      isAuthenticated: authState.isAuthenticated, isLoading: authState.isLoading,
      error: authState.error, permissions: authState.permissions,
      login, forgotPassword, resetPassword, setPassword, logout,
    }}>
      {children}
    </AuthContext.Provider>
  )
}

export function useAuth() {
  const ctx = useContext(AuthContext)
  if (!ctx) throw new Error('useAuth must be used inside <AuthProvider>')
  return ctx
}

export default AuthContext
