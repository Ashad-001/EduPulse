import { useEffect, useMemo, useRef, useSyncExternalStore } from 'react'
import useInstitutions from '../context/InstitutionContext'
import { createMembershipStore } from '../context/membershipStore'
import membershipService from '../services/memberships'
import { rolePresentation } from '../services/institutionData'
import { usernameError } from '../services/membershipData'
import { DateValue, InstitutionState, StatusBadge } from '../components/institutions/InstitutionUI'
import useInstitutionDialog from '../components/institutions/useInstitutionDialog'
import '../components/institutions/members.css'

function MemberDialog({ state, store, institution, fallback }) {
  const matchedHeading = useRef(null)
  const d = state.dialog
  const open = Boolean(d), matched = Boolean(d?.account)
  const { ref, trapFocus, cancel } = useInstitutionDialog(open, store.closeDialog, fallback)
  const busy = Boolean(d?.pending), locked = d?.pending === 'write' || d?.pending === 'reconcile' || d?.reconcile
  useEffect(() => {
    if (matched) matchedHeading.current?.focus()
    else if (open) ref.current.querySelector('input')?.focus()
  }, [matched, open])
  useEffect(() => {
    if (d?.error && !d.pending) ref.current.querySelector('[aria-invalid="true"]')?.focus()
  }, [d?.error, d?.pending])
  const errorId = 'member-dialog-error'
  const fields = { ...d?.fields, ...(d?.username?.trim() && usernameError(d.username) ? { username: usernameError(d.username) } : {}) }
  const fieldProps = key => ({ 'aria-invalid': Boolean(fields[key]), 'aria-describedby': fields[key] ? `member-error-${key}` : undefined })
  const fieldError = key => fields[key] ? <p id={`member-error-${key}`} className="im-field-error" aria-live="polite">{fields[key]}</p> : null
  return <dialog ref={ref} className="im-dialog" aria-labelledby="member-dialog-title" aria-describedby="member-dialog-description" onKeyDown={trapFocus} onCancel={cancel}>
    {d && <form noValidate onSubmit={event => { event.preventDefault(); if (d.reconcile) store.reconcile(); else if (d.kind === 'deactivate') store.deactivate(); else if (d.account) store.create(); else store.lookup() }} aria-busy={busy}>
      <p className="iw-eyebrow">INSTITUTION / MEMBERS</p>
      <h2 id="member-dialog-title">{d.kind === 'add' ? 'Add member' : 'Deactivate membership?'}</h2>
      {d.kind === 'add' ? <>
        <p id="member-dialog-description" className="im-step">{d.account ? 'STEP 2 OF 2 / CONFIRM MEMBERSHIP' : 'STEP 1 OF 2 / FIND EXISTING ACCOUNT'}</p>
        {!d.account ? <>
          <p>Find an existing active account by exact username. No email lookup, invitations or public directory.</p>
          <div className="im-field"><label htmlFor="member-username">Exact username</label><input id="member-username" autoComplete="off" spellCheck={false} value={d.username} disabled={busy || d.reconcile} onChange={event => store.editUsername(event.target.value)} {...fieldProps('username')} />{fieldError('username')}<p className="im-caption">Enter the complete username. This does not create an account.</p></div>
        </> : <>
          <section className="im-match" aria-label="Matched account"><p>Eligible account found</p><h3 ref={matchedHeading} tabIndex={-1}>{d.account.username}</h3><p>Matched username · no profile information</p></section>
          <button className="ed-button im-change" type="button" disabled={busy || d.reconcile} onClick={() => store.editUsername(d.username)}>Change account</button>
          <div className="im-field"><label htmlFor="member-role">Institutional role</label><select id="member-role" value={d.role} disabled={busy || d.reconcile} onChange={event => store.chooseRole(event.target.value)} {...fieldProps('institutional_role')}><option value="" disabled>Choose a role</option><option value="teacher">Teacher</option><option value="student">Student</option></select>{fieldError('institutional_role')}</div>
          {d.role === 'student' && <div className="im-field"><label htmlFor="member-identifier">Student identifier · optional</label><input id="member-identifier" placeholder="Optional institution-local identifier" autoComplete="off" value={d.identifier} disabled={busy || d.reconcile} onChange={event => store.editIdentifier(event.target.value)} {...fieldProps('student_identifier')} />{fieldError('student_identifier')}<p className="im-caption">Up to 64 characters after trimming and uppercasing. Blank is not recorded.</p></div>}
          <p>Add <strong>{d.account.username}</strong>{d.role ? ` as a ${d.role}` : ''} to <strong>{institution.name}</strong>.</p>
        </>}
      </> : <>
        <p id="member-dialog-description">Remove institutional access. Preserve the record.</p>
        <section className="im-match"><h3>{d.member.username}</h3><p>{rolePresentation(d.member.institutional_role).label}</p></section>
        <p>This membership will lose access to institutional resources. Its history will be retained.</p>
        <p>The global user account will not be deleted or disabled. Global account privileges remain unchanged.</p>
        {d.member.institutional_role === 'institution_admin' && <p className="iw-notice">The last usable institution administrator must remain active. The server checks this before deactivation.</p>}
      </>}
      {d.error && <p className="im-error" id={errorId} role="alert">{d.error}</p>}
      {locked && <p className="im-caption" role="status">{d.reconcile ? 'Check the server state before continuing.' : 'Please wait. Closing a request cannot undo a server operation.'}</p>}
      <div className="im-dialog-actions"><button type="button" className="ed-button" disabled={Boolean(locked)} onClick={() => store.closeDialog()}>Cancel</button><button className="ed-button ed-primary" type="submit" disabled={busy || (!d.reconcile && d.kind === 'add' && (d.account ? !d.role : Boolean(usernameError(d.username))))}>{d.pending === 'lookup' ? 'Finding account…' : d.pending === 'write' ? 'Submitting…' : d.pending === 'reconcile' ? 'Refreshing…' : d.reconcile ? 'Refresh current list' : d.kind === 'deactivate' ? 'Deactivate membership' : d.account ? 'Add to institution' : 'Find account'}</button></div>
    </form>}
  </dialog>
}

export default function InstitutionMembers() {
  const { owner, selected, overview, workspaceStatus, invalidateAccess } = useInstitutions()
  const allowed = workspaceStatus === 'ready' && selected?.institutional_role === 'institution_admin' && overview?.status === 'active'
  const scope = allowed ? `${owner}:${overview.id}:${selected.membership_id}` : null
  const store = useMemo(() => createMembershipStore(membershipService, invalidateAccess), [invalidateAccess])
  const state = useSyncExternalStore(store.subscribe, store.getSnapshot)
  const heading = useRef(null), addButton = useRef(null)
  useEffect(() => {
    if (scope) store.start(scope, overview.id)
    else store.reset()
    return () => store.reset()
  }, [scope, overview?.id, store])
  useEffect(() => { if (scope && state.scope === scope) heading.current?.focus() }, [scope, state.scope])
  // Never render data belonging to an old owner or institution, even before cleanup.
  if (!allowed || state.scope !== scope) return <InstitutionState title="Loading members" loading>Checking current institutional membership.</InstitutionState>
  const { page, status, notice } = state
  return <section className="im-members" aria-labelledby="members-heading">
    <header className="iw-heading"><p className="iw-eyebrow">INSTITUTION / ADMINISTRATOR · {overview.name}</p><h1 id="members-heading" tabIndex={-1} ref={heading}>Members</h1><p>Known accounts. Clear responsibilities. Preserved history.</p></header>
    <button ref={addButton} className="ed-button ed-primary im-add" onClick={() => store.openAdd()}>Add member</button>
    <p className="iw-notice">Find an existing active account by exact username. No email lookup, invitations or public directory.</p>
    {notice && <p role="status" className="im-feedback">{notice}</p>}
    <div aria-busy={status === 'loading'}>
      {status === 'loading' || status === 'idle' ? <InstitutionState title="Loading members" loading>Retrieving the current membership page.</InstitutionState>
        : status === 'error' ? <InstitutionState title="Members unavailable" onRetry={() => store.loadPage()}>{state.error}</InstitutionState>
          : page.count === 0 ? <InstitutionState title="No memberships returned">No membership records are available in this institution.</InstitutionState>
            : <div className="im-table-wrap"><table className="im-table"><caption className="ed-sr-only">Institution memberships. Dates are shown in UTC.</caption><thead><tr><th scope="col">Username</th><th scope="col">Institutional role</th><th scope="col">Status</th><th scope="col">Student identifier</th><th scope="col">Membership dates</th><th scope="col">Action</th></tr></thead><tbody>{page.results.map(member => <tr key={member.id}>
              <th scope="row" className="im-username">{member.username}</th>
              <td data-label="Institutional role"><span className="iw-role">{rolePresentation(member.institutional_role).label}</span></td>
              <td data-label="Status"><StatusBadge value={member.status} /></td>
              <td data-label="Student identifier">{member.student_identifier || 'Not recorded'}</td>
              <td data-label="Membership dates" className="im-dates"><p>Created <DateValue value={member.created_at} /></p>{member.status === 'deactivated' && <p>Deactivated <DateValue value={member.deactivated_at} /></p>}</td>
              <td data-label="Action">{member.status === 'active' ? <button className="ed-button" aria-label={`Deactivate ${member.username}`} onClick={() => store.openDeactivate(member)}>Deactivate<span className="im-mobile-word"> membership</span></button> : <span className="im-caption">History retained</span>}</td>
            </tr>)}</tbody></table><p className="im-table-note">Active and deactivated memberships. Global accounts remain separate. Dates shown in UTC.</p></div>}
    </div>
    {page && <nav className="iw-pagination" aria-label="Membership pages"><p>{page.count} membership {page.count === 1 ? 'record' : 'records'} · 20 per page · Page {page.page}</p><div><button className="ed-button" disabled={page.previous === null} onClick={() => store.loadPage(page.previous)}>Previous</button><button className="ed-button" disabled={page.next === null} onClick={() => store.loadPage(page.next)}>Next</button></div></nav>}
    <MemberDialog state={state} store={store} institution={overview} fallback={addButton} />
  </section>
}
