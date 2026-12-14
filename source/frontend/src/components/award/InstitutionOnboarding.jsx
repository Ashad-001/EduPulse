import { useState } from 'react'
import api from '../../services/api'
import { auditTime, errorMessage } from './awardAdmin.mjs'

export function useSetupAction() {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  async function send(path, body, message) {
    setBusy(true)
    setError('')
    setNotice('')
    try {
      const { data } = await api.post(path, body)
      if (message) setNotice(message)
      return data
    } catch (failure) {
      setError(errorMessage(failure))
      return null
    } finally { setBusy(false) }
  }
  return { send, busy, error, notice }
}

export function SetupMessages({ state }) {
  return <>{state.error && <p role="alert" className="aa-error">{state.error}</p>}
    {state.notice && <p role="status" className="aa-notice">{state.notice}</p>}</>
}

export function InstitutionSettings({ base, name, code, refresh }) {
  const state = useSetupAction()
  return <section className="aa-panel aa-stack aa-institution-profile" aria-label="Institution settings">
    <div><h2>Institution profile</h2><p className="aa-muted">{code}</p></div>
    <form className="aa-form" onSubmit={async event => {
      event.preventDefault()
      const fields = new FormData(event.currentTarget)
      if (await state.send(base + 'settings/', { name: fields.get('name') }, 'Institution settings saved.')) refresh()
    }}>
      <label>Institution name<input name="name" defaultValue={name} required maxLength={200} /></label>
      <button className="ed-button ed-primary" disabled={state.busy}>Save settings</button>
    </form>
    <SetupMessages state={state} />
  </section>
}

export function PersonForm({ base, saved }) {
  const state = useSetupAction()
  return <form className="aa-form" onSubmit={async event => {
    event.preventDefault()
    const fields = Object.fromEntries(new FormData(event.currentTarget))
    if (await state.send(base + 'people/provision/', fields)) saved()
  }}>
    <label>First name<input name="first_name" required maxLength={150} /></label>
    <label>Last name<input name="last_name" required maxLength={150} /></label>
    <label>Institutional ID<input name="identifier" required maxLength={64} pattern="[A-Za-z0-9][A-Za-z0-9_\-]*" /></label>
    <label>Role<select name="role"><option value="teacher">Teacher</option><option value="student">Student</option></select></label>
    <p>The account will be ready for a private activation link.</p>
    <SetupMessages state={state} />
    <button className="ed-button ed-primary" disabled={state.busy}>Create account</button>
  </form>
}

export function AccountAction({ base, person, operation, onComplete }) {
  const state = useSetupAction()
  const [activation, setActivation] = useState('')
  const [confirm, setConfirm] = useState(false)
  const [copied, setCopied] = useState(false)
  const issue = operation === 'activation'
  return <div className="aa-stack">
    <p>{person.name} · {person.identifier || person.role}</p>
    {activation ? <>
      <p>Share this one-time link with the intended person through a private channel. It expires in one hour.</p>
      <label>Private activation link<input readOnly value={activation} autoComplete="off" /></label>
      <button className="ed-button" onClick={async () => {
        try { await navigator.clipboard.writeText(activation); setCopied(true) } catch { setCopied(false) }
      }}>{copied ? 'Link copied' : 'Copy private link'}</button>
    </> : <>
      <p>{issue ? 'Generating a link invalidates any earlier activation link for this account.'
        : 'This ends access for this account and revokes its browser sessions. Academic history is retained.'}</p>
      <label className="aa-moodle-confirm"><input type="checkbox" checked={confirm} onChange={event => setConfirm(event.target.checked)} />
        {issue ? 'I will share this link privately with this person.' : 'I confirm that this account should be deactivated.'}</label>
      <button className={issue ? 'ed-button ed-primary' : 'ed-button'} disabled={!confirm || state.busy}
        onClick={async () => {
          const response = await state.send(base + 'people/' + person.id + '/' + operation + '/', {})
          if (!response) return
          if (issue) setActivation(window.location.origin + response.activation)
          else onComplete()
        }}>{issue ? 'Generate private link' : 'Deactivate account'}</button>
    </>}
    <SetupMessages state={state} />
  </div>
}

export function PublicationAuthority({ base, assignments, grants, reload }) {
  const state = useSetupAction()
  const [revoke, setRevoke] = useState(null)
  return <section className="aa-panel aa-stack" aria-label="Manage publication authority">
    <div><h2>Academic data authorization</h2><p>Grade release requires an active teaching assignment and a current grant for that offering.</p></div>
    {!assignments.length ? <p className="aa-empty">Open an offering and assign a teacher before granting publication authority.</p> :
      <form className="aa-form" onSubmit={async event => {
        event.preventDefault()
        const form = event.currentTarget
        const fields = new FormData(form)
        const assignment = assignments[Number(fields.get('assignment'))]
        if (!assignment) return
        const { membership_id, offering_id } = assignment
        if (await state.send(base + 'access/publication/', { membership_id, offering_id,
          decision: fields.get('decision'), days: Number(fields.get('days')) }, 'Publication authority granted.')) {
          form.reset()
          reload()
        }
      }}>
        <label>Teacher and offering<select name="assignment" required defaultValue="">
          <option value="">Choose an active assignment</option>
          {assignments.map((item, index) => <option key={item.membership_id + '-' + item.offering_id} value={index}>{item.label}</option>)}
        </select></label>
        <label>Decision reference<input name="decision" required maxLength={128} aria-describedby="aa-decision-help" />
          <small id="aa-decision-help">Use the institution’s approval reference.</small></label>
        <label>Valid for days<input name="days" type="number" min={1} max={180} defaultValue={30} required aria-describedby="aa-expiry-help" />
          <small id="aa-expiry-help">Authority ends at expiry. Existing grade releases remain recorded.</small></label>
        <button className="ed-button ed-primary" disabled={state.busy}>Grant publication authority</button>
      </form>}
    <h3>Current publication grants</h3>
    {grants.length === 0 && <p className="aa-empty">No effective publication grants.</p>}
    {grants.length > 0 && <ul className="aa-managed-courses aa-grant-list">{grants.map(grant => <li key={grant.id}>
      <div><strong>{grant.teacher} · {grant.offering}</strong>
        <p>{grant.code} · {grant.section} · Expires {auditTime(grant.expires_at)}</p>
        <p>Decision reference {grant.decision_reference}</p></div>
      {revoke === grant.id ? <div className="aa-actions">
        <button className="ed-button" disabled={state.busy} onClick={async () => {
          if (await state.send(base + 'access/publication/' + grant.id + '/revoke/', {}, 'Publication authority revoked.')) {
            setRevoke(null)
            reload()
          }
        }}>Confirm revocation</button>
        <button className="ed-button" onClick={() => setRevoke(null)}>Cancel</button>
      </div> : <button className="ed-button" onClick={() => setRevoke(grant.id)}>Revoke authority</button>}
    </li>)}</ul>}
    <SetupMessages state={state} />
  </section>
}

export function MoodleOwnership({ base, sourceId, reload }) {
  const state = useSetupAction()
  const [checked, setChecked] = useState(false)
  return <details className="aa-notice">
    <summary>Authorize Moodle as the result source</summary>
    <p>This policy permits reviewed grade imports from the bound Moodle installation. Teachers release grades separately.</p>
    <label className="aa-moodle-confirm"><input type="checkbox" checked={checked} onChange={event => setChecked(event.target.checked)} />
      I authorize this Moodle source for institutional assessment results.</label>
    <button className="ed-button" disabled={!checked || state.busy} onClick={async () => {
      if (await state.send(base + 'moodle-ownership/', { expected_source_id: sourceId }, 'Moodle result ownership authorized.')) reload()
    }}>Authorize result source</button>
    <SetupMessages state={state} />
  </details>
}
