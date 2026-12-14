import { useEffect, useMemo, useRef, useSyncExternalStore } from 'react'
import { Link } from 'react-router-dom'
import useInstitutions from '../context/InstitutionContext'
import { createAcademicStore } from '../context/academicStore'
import academicService from '../services/academics'
import { academicAccess, academicStatuses, offeringForm, termForm, writableTerm } from '../services/academicData'
import { rolePresentation } from '../services/institutionData'
import { DateValue, InstitutionState, StatusBadge } from '../components/institutions/InstitutionUI'
import { institutionStatus } from '../components/institutions/institutionPresentation'
import useInstitutionDialog from '../components/institutions/useInstitutionDialog'
import '../components/institutions/members.css'
import '../components/institutions/academics.css'

function AcademicDialog({ kind, state, store, fallback }) {
  const d=state.dialog, {ref,trapFocus,cancel}=useInstitutionDialog(Boolean(d),store.closeDialog,fallback)
  const isTerm=kind==='terms', busy=Boolean(d?.pending), policyBlocked=state.policyStatus!=='ready'||!state.policy?.local_creation_allowed, locked=busy||Boolean(d?.reconcile)||policyBlocked
  const validation=d?(isTerm?termForm(d.values):offeringForm(d.values,state.terms??[])):{errors:{}}
  useEffect(()=>{if(d?.error&&!d.pending)ref.current.querySelector('[aria-invalid="true"]')?.focus()},[d?.error,d?.pending,ref])
  const props=key=>({id:`academic-${key}`,value:d.values[key],disabled:locked,onChange:event=>store.edit(key,event.target.value),onBlur:()=>store.touch(key),'aria-invalid':Boolean(d.errors[key]),'aria-describedby':d.errors[key]?`academic-error-${key}`:undefined})
  const field=(key,title,type='text')=><div className="im-field" key={key}><label htmlFor={`academic-${key}`}>{title}</label><input type={type} {...props(key)} autoComplete="off" />{error(key)}</div>
  const error=key=>d.errors[key]?<p className="im-field-error" id={`academic-error-${key}`} aria-live="polite">{d.errors[key]}</p>:null
  return <dialog ref={ref} className="im-dialog ia-dialog" aria-labelledby="academic-dialog-title" aria-describedby="academic-dialog-description" onKeyDown={trapFocus} onCancel={cancel}>
    {d&&<form noValidate aria-busy={busy} onSubmit={event=>{event.preventDefault();if(d.reconcile)store.reconcile();else store.submit()}}>
      <p className="iw-eyebrow">EDUPULSE / INSTITUTIONAL WORKSPACE</p>
      <h2 id="academic-dialog-title">{isTerm?'Create academic term':'Create course offering'}</h2>
      <p id="academic-dialog-description">{isTerm?'Dates define the term; history stays intact.':'A course section belongs to one academic term.'}</p>
      {isTerm?<>{field('code','Term code')}{field('name','Term name')}{field('start_date','Start date','date')}{field('end_date','End date','date')}</>:<>
        <div className="im-field"><label htmlFor="academic-academic_term">Academic term</label><select {...props('academic_term')}><option value="" disabled>Choose an authorized planned/open term</option>{(state.terms??[]).filter(writableTerm).map(term=><option key={term.id} value={term.id}>{term.code} · {term.name}</option>)}</select>{error('academic_term')}</div>
        {field('course_code','Course code')}{field('title','Title')}{field('section','Section')}
      </>}
      <div className="im-field"><label htmlFor="academic-status">Status</label><select {...props('status')}>{academicStatuses.map(status=><option key={status} value={status}>{institutionStatus(status).label}</option>)}</select>{error('status')}</div>
      <p className="im-caption">{isTerm?'Codes are unique within this institution. Use up to 32 letters, digits, hyphens or underscores. Start date must not follow end date.':'Course code and section use up to 32 letters, digits, hyphens or underscores. Term + normalized course code + section must be unique.'} Editing and deletion are unavailable.</p>
      {d.error&&<p className="im-error" role="alert">{d.error}</p>}
      {locked&&<p className="im-caption" role="status">{d.reconcile?'Refresh current records before another submission.':'Please wait. Closing a request cannot undo a server operation.'}</p>}
      <div className="im-dialog-actions"><button className="ed-button" type="button" disabled={busy||d.reconcile} onClick={()=>store.closeDialog()}>Cancel</button><button className="ed-button ed-primary" disabled={busy||!d.reconcile&&(policyBlocked||Object.keys(validation.errors).length>0)} type="submit">{busy?d.pending==='reconcile'?'Refreshing…':'Creating…':d.reconcile?'Refresh current records':isTerm?'Create term':'Create offering'}</button></div>
    </form>}
  </dialog>
}

export default function InstitutionAcademics({kind}) {
  const {owner,selected,overview,workspaceStatus,invalidateAccess}=useInstitutions()
  const role=selected?.institutional_role, access=academicAccess(role,kind)
  const allowed=workspaceStatus==='ready'&&overview?.status==='active'&&access.read
  const scope=allowed?`${owner}:${overview.id}:${selected.membership_id}:${role}`:null
  const store=useMemo(()=>createAcademicStore(academicService,kind,invalidateAccess),[kind,invalidateAccess])
  const state=useSyncExternalStore(store.subscribe,store.getSnapshot), heading=useRef(null),createButton=useRef(null)
  useEffect(()=>{if(scope)store.start(scope,overview.id,role);else store.reset();return()=>store.reset()},[scope,overview?.id,role,store])
  useEffect(()=>{
    if(!scope||!access.create)return
    const refresh=()=>{if(!document.hidden)store.loadOwnership()}
    window.addEventListener('focus',refresh);document.addEventListener('visibilitychange',refresh)
    const timer=setInterval(refresh,30000)
    return()=>{window.removeEventListener('focus',refresh);document.removeEventListener('visibilitychange',refresh);clearInterval(timer)}
  },[scope,access.create,store])
  useEffect(()=>{if(scope&&state.scope===scope)heading.current?.focus()},[scope,state.scope])
  if(!allowed||state.scope!==scope)return <InstitutionState title="Loading academic records" loading>Checking your current institutional access.</InstitutionState>
  const isTerm=kind==='terms',title=isTerm?'Academic terms':role==='teacher'?'My assigned courses':role==='student'?'My courses':'Course offerings'
  const {page,status,terms,termStatus}=state
  const local=state.policyStatus==='ready'&&state.policy?.ownership==='local'&&state.policy.local_creation_allowed
  const canCreate=access.create&&local&&(isTerm||termStatus==='ready'&&terms.some(writableTerm))
  const termLabel=id=>terms?.find(term=>term.id===id)
  const description=isTerm?'Define a term once; preserve its academic history.':role==='teacher'?'Only course offerings available through your current teaching assignments.':role==='student'?'Course offerings available through your active enrollments.':'Organize each course section within its academic term.'
  return <section className="im-members ia-academics" aria-labelledby="academics-heading">
    <header className="iw-heading"><p className="iw-eyebrow">INSTITUTION / {rolePresentation(role).label.toUpperCase()} · {overview.name}</p><h1 ref={heading} id="academics-heading" tabIndex={-1}>{title}</h1><p>{description}</p></header>
    <div className="ia-controls">
      {!isTerm&&<div className="im-field ia-filter"><label htmlFor="offering-term-filter">Academic term</label><select id="offering-term-filter" value={state.filter??''} disabled={termStatus!=='ready'||Boolean(state.dialog)} onChange={event=>store.changeTerm(event.target.value===''?null:Number(event.target.value))}><option value="">All authorized terms</option>{(terms??[]).map(term=><option key={term.id} value={term.id}>{term.code} · {term.name}</option>)}</select></div>}
      {access.create&&<button ref={createButton} className="ed-button ed-primary im-add" disabled={!canCreate} onClick={()=>store.openCreate()}>{isTerm?'Create term':'Create offering'}</button>}
    </div>
    {access.create&&<section className="iw-notice" aria-label="Academic resource ownership" aria-live="polite">
      {state.policyStatus==='ready' && <StatusBadge value={state.policy.ownership} />}
      {state.policyStatus==='error'?<><p>{state.policyError}</p><button className="ed-text-button" onClick={()=>store.loadOwnership()}>Retry ownership check</button></>:state.policyStatus!=='ready'?<p>Checking academic resource ownership before enabling local creation…</p>:state.policy.ownership==='external'?<p>This academic resource is managed by your institution's designated external system. Local creation is disabled. No connector or active synchronization is implied.</p>:state.policy.ownership==='unconfigured'?<p>Academic ownership is unconfigured. An authorized platform operator must explicitly configure ownership before local management is permitted.</p>:<p>This academic resource is locally managed in EduPulse. Your current institutional permissions still apply.</p>}
    </section>}
    {!isTerm&&termStatus==='loading'&&<p className="iw-notice" role="status">Loading authorized term labels and options…</p>}
    {!isTerm&&termStatus==='error'&&<InstitutionState title="Academic terms unavailable" onRetry={()=>store.loadTerms()}>{state.termError}</InstitutionState>}
    {!isTerm&&access.create&&local&&termStatus==='ready'&&!terms.some(writableTerm)&&<p className="iw-notice">A planned or open academic term is required to create an offering. <Link to={`/institutions/${overview.id}/terms`}>View academic terms</Link>.</p>}
    {state.notice&&<p className="im-feedback" role="status">{state.notice}</p>}
    <div aria-busy={status==='loading'} aria-live="polite">
      {status==='idle'||status==='loading'?<InstitutionState title={isTerm?'Loading academic terms':'Loading course offerings'} loading>Retrieving the current authorized page.</InstitutionState>:status==='error'?<InstitutionState title="Academic records unavailable" onRetry={()=>store.loadPage()}>{state.error}</InstitutionState>:page.count===0?<InstitutionState title={isTerm?'No academic terms':'No course offerings'}>{isTerm?'No academic terms have been returned for this institution.':state.filter?'No authorized offerings were returned for the selected term.':'No course offerings are currently available through your institutional membership.'}</InstitutionState>:<div className="im-table-wrap"><table className={`im-table ia-table ${isTerm?'ia-terms':'ia-offerings'}`}><caption className="ed-sr-only">{title} in {overview.name}</caption><thead><tr>{(isTerm?['Code','Term name','Date range','Status']:['Course code','Title','Section','Academic term','Status','Workspace']).map(column=><th key={column} scope="col">{column}</th>)}</tr></thead><tbody>{page.results.map(record=><tr key={record.id}>
        <th scope="row" className="im-username">{isTerm?record.code:record.course_code}</th>
        {isTerm?<><td data-label="Term name">{record.name}</td><td data-label="Date range"><DateValue value={record.start_date} dateOnly /> – <DateValue value={record.end_date} dateOnly /></td></>:<><td data-label="Title">{record.title}</td><td data-label="Section">{record.section}</td><td data-label="Academic term">{termLabel(record.academic_term)?<><strong>{termLabel(record.academic_term).code}</strong><span className="ia-term-name">{termLabel(record.academic_term).name}</span></>:<span>Term information unavailable</span>}</td></>}
        <td data-label="Status"><StatusBadge value={record.status}/></td>
        {!isTerm&&<td data-label="Workspace"><Link className="ed-button" aria-label={`Open ${record.course_code} section ${record.section}${termLabel(record.academic_term) ? ` in ${termLabel(record.academic_term).code}` : ''}`} to={`/institutions/${overview.id}/offerings/${record.id}`}>Open course</Link></td>}
      </tr>)}</tbody></table></div>}
    </div>
    {page&&<nav className="iw-pagination" aria-label={isTerm?'Academic term pages':'Course offering pages'}><p>{page.count} {page.count===1?'record':'records'} · 20 per page · Page {page.page}</p><div><button className="ed-button" disabled={page.previous===null} onClick={()=>store.loadPage(page.previous)}>Previous</button><button className="ed-button" disabled={page.next===null} onClick={()=>store.loadPage(page.next)}>Next</button></div></nav>}
    <p className="iw-notice">{isTerm?'Local creation requires explicit local ownership and institutional permission. Existing terms cannot be edited, deleted, opened or archived through this interface.':'Course identity is shown by its code and title. Open an offering to view its academic information and authorized records. Registration and teaching-allocation changes are managed outside the course workspace.'}</p>
    <AcademicDialog kind={kind} state={state} store={store} fallback={createButton}/>
  </section>
}
