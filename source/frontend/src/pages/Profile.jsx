import { useState } from 'react'
import { Link } from 'react-router-dom'
import api from '../services/api'
import useAuth from '../hooks/useAuth'
import './account-profile.css'

const emptyResult = { status: 'idle', message: '' }

function Feedback({ result }) {
  if (!result.message) return null
  return <p className={result.status === 'error' ? 'ap-error' : 'ap-feedback'}
    role={result.status === 'error' ? 'alert' : 'status'}>{result.message}</p>
}

function apiMessage(error, fields, fallback) {
  const data = error.response?.data
  for (const field of fields) {
    const value = field.startsWith('profile.') ? data?.profile?.[field.slice(8)] : data?.[field]
    if (Array.isArray(value) && typeof value[0] === 'string') return value[0]
  }
  return fallback
}

function AccountDetails({ user, refreshProfile }) {
  const [result, setResult] = useState(emptyResult)
  const [hasChanges, setHasChanges] = useState(false)
  const [confirmed, setConfirmed] = useState(user)
  const teacher = user.role === 'teacher'
  const displayName = [confirmed.first_name, confirmed.last_name].filter(Boolean).join(' ').trim()
  const saving = result.status === 'pending'

  async function save(event) {
    event.preventDefault()
    if (saving || !hasChanges) return
    const form = event.currentTarget
    const data = new FormData(form)
    if (!data.get('photo')?.size) data.delete('photo')
    setResult({ status: 'pending', message: 'Saving account information…' })
    try {
      const response = await api.patch('/auth/profile/', data)
      setConfirmed(response.data)
      setHasChanges(false)
      form.elements.photo.value = ''
    } catch (error) {
      setResult({ status: 'error', message: apiMessage(error,
        ['first_name', 'last_name', 'email', 'photo', 'profile.department', 'profile.subjects', 'profile.bio'],
        'Account information could not be saved. Try again.') })
      return
    }
    try {
      await refreshProfile()
      setResult({ status: 'success', message: 'Account information saved.' })
    } catch {
      setResult({ status: 'error', message: 'Account information saved. Reload to refresh the account shown elsewhere.' })
    }
  }

  return <section className="ed-card ap-card" aria-labelledby="ap-information">
    <div><h2 id="ap-information">Account information</h2><p>Manage your name, email, and profile photo.</p></div>
    <dl className="ap-identity">
      <div><dt>Display name</dt><dd>{displayName || 'Not provided'}</dd></div>
      <div><dt>Username <span>· Read only</span></dt><dd>{confirmed.username}</dd></div>
    </dl>
    <form onSubmit={save} onChange={() => setHasChanges(true)} aria-busy={saving}>
      <fieldset disabled={saving} className="ap-fields">
        <label>First name<input name="first_name" autoComplete="given-name" defaultValue={user.first_name ?? ''} /></label>
        <label>Last name<input name="last_name" autoComplete="family-name" defaultValue={user.last_name ?? ''} /></label>
        <label className="ap-wide">Email<input name="email" type="email" autoComplete="email" defaultValue={user.email ?? ''} /></label>
        {teacher && <>
          <label>Department<input name="profile.department" defaultValue={user.profile?.department ?? ''} /></label>
          <label>Subjects (comma-separated)<input name="profile.subjects" defaultValue={user.profile?.subjects ?? ''} /></label>
          <label className="ap-wide">Bio<textarea name="profile.bio" rows={3} defaultValue={user.profile?.bio ?? ''} /></label>
        </>}
        <label className="ap-wide">Profile photo<input name="photo" type="file" accept=".jpg,.jpeg,.png,.webp" /></label>
      </fieldset>
      <div className="ap-actions"><button className="ed-button ed-primary" type="submit" disabled={saving || !hasChanges}>Save changes</button></div>
      <Feedback result={result} />
    </form>
  </section>
}

function Security({ logout }) {
  const [result, setResult] = useState(emptyResult)
  const pending = result.status === 'pending'

  async function updatePassword(event) {
    event.preventDefault()
    if (pending) return
    const form = event.currentTarget
    const values = Object.fromEntries(new FormData(form))
    setResult({ status: 'pending', message: 'Updating password…' })
    try {
      await api.post('/auth/change-password/', values)
      form.reset()
      setResult({ status: 'success', message: 'Password updated. Use your new password the next time you sign in.' })
    } catch (error) {
      setResult({ status: 'error', message: apiMessage(error, ['current_password', 'new_password'],
        'Your password could not be updated. Try again.') })
    }
  }

  return <section className="ed-card ap-card" aria-labelledby="ap-security">
    <div><h2 id="ap-security">Session and security</h2><p>Change the password you use to sign in to EduPulse.</p></div>
    <form onSubmit={updatePassword} aria-busy={pending}>
      <fieldset className="ap-fields" disabled={pending}>
        <label className="ap-wide">Current password<input type="password" name="current_password" autoComplete="current-password" required /></label>
        <label className="ap-wide">New password<input type="password" name="new_password" autoComplete="new-password" required /></label>
      </fieldset>
      <div className="ap-actions"><button className="ed-button" type="submit" disabled={pending}>Update password</button></div>
      <Feedback result={result} />
    </form>
    <div className="ap-signout"><button className="ed-button" type="button" onClick={logout}>Sign out</button></div>
  </section>
}

export default function Profile() {
  const { user, refreshProfile, logout } = useAuth()

  return <div className="ap-page">
    <header className="ap-heading">
      <p className="ed-eyebrow">YOUR EDUPULSE ACCOUNT</p>
      <h1>Account profile</h1>
      <p>Manage the details you use across EduPulse.</p>
    </header>
    <div className="ap-layout">
      <AccountDetails key={user.id} user={user} refreshProfile={refreshProfile} />
      <div className="ap-side">
        <section className="ed-card ap-card ap-access" aria-labelledby="ap-access">
          <div><h2 id="ap-access">Account access</h2><p>This is your global EduPulse account. Each institution manages its own memberships and academic permissions.</p></div>
          <div><Link className="ed-button" to="/institutions">View my institutions</Link></div>
        </section>
        <Security logout={logout} />
      </div>
    </div>
  </div>
}
