import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import api from '../services/api'
import { errorMessage } from '../components/award/awardAdmin.mjs'
import '../components/award/award-admin.css'

function readActivation() {
  const match = /^#([1-9]\d*)\.([a-z0-9]+-[a-f0-9]{32})$/.exec(window.location.hash)
  return match ? { membership_id: Number(match[1]), token: match[2] } : null
}

export default function ActivateInstitutionAccount() {
  const [activation, setActivation] = useState(readActivation)
  const [username, setUsername] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  useEffect(() => {
    if (window.location.hash) window.history.replaceState(window.history.state, '', window.location.pathname)
  }, [])
  async function submit(event) {
    event.preventDefault()
    const form = event.currentTarget
    const fields = new FormData(form)
    if (fields.get('password') !== fields.get('confirm')) {
      setError('Enter the same password twice.')
      return
    }
    const password = fields.get('password')
    form.reset()
    setBusy(true)
    setError('')
    try {
      const { data } = await api.post('/auth/institution-activation/', { ...activation, password })
      setUsername(data.username)
      setActivation(null)
      window.history.replaceState(window.history.state, '', window.location.pathname)
    } catch (failure) { setError(errorMessage(failure)) } finally { setBusy(false) }
  }
  return <main className="aa-workspace aa-stack" style={{ maxWidth: '34rem', margin: '4rem auto', paddingInline: '1rem' }}>
    <section className="aa-panel aa-stack">
      <h1>Activate your EduPulse account</h1>
      {username ? <>
        <p>Your account is active. Sign in with this username and the password you just set.</p>
        <p><strong>{username}</strong></p>
        <Link className="ed-button ed-primary" to="/login">Go to sign in</Link>
      </> : activation ? <form className="aa-form" onSubmit={submit}>
        <p>Choose a password of at least 12 characters.</p>
        <label>New password<input name="password" type="password" autoComplete="new-password" minLength={12} maxLength={256} required /></label>
        <label>Confirm password<input name="confirm" type="password" autoComplete="new-password" minLength={12} maxLength={256} required /></label>
        {error && <p className="aa-error" role="alert">{error}</p>}
        <button className="ed-button ed-primary" disabled={busy}>Activate account</button>
      </form> : <p>Open the private activation link from your institution administrator.</p>}
    </section>
  </main>
}
