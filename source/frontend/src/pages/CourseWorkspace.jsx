import { AwardTeacherCourse } from '../components/award/AwardTeacher'
import { V3TeacherCourse } from './V3Teacher'
import { V3StudentCourse } from './V3Student'
import ManagedCourseGrades from '../components/award/ManagedCourseGrades'
import '../components/award/award-admin.css'
import { useEffect, useMemo, useRef, useState, useSyncExternalStore } from 'react'
import { Link, useParams } from 'react-router-dom'
import useInstitutions from '../context/InstitutionContext'
import { createCourseStore } from '../context/courseStore'
import api from '../services/api'
import courseService from '../services/courses'
import { CourseIntelligence } from './TeacherCommand'
import IntegratedEvidenceQueue from './IntegratedEvidenceQueue'
import ImportedPublicationQueue from './ImportedPublicationQueue'
import { StudentCourse } from './StudentWorkspace'
import { rolePresentation } from '../services/institutionData'
import { DateValue, InstitutionState, StatusBadge } from '../components/institutions/InstitutionUI'
import '../components/institutions/members.css'
import '../components/institutions/academics.css'
import '../components/institutions/course.css'

function Records({ kind, state, role, store }) {
  const assignment = kind === 'assignments', admin = role === 'institution_admin', own = role === 'student'
  const title = assignment ? admin ? 'Teaching assignments' : 'My teaching assignment' : admin ? 'Student enrollments' : own ? 'Your enrollment' : 'Assigned roster'
  const { page, status, error } = state
  const columns = assignment ? ['Teacher membership', 'Assignment status', 'Assigned', 'Revoked']
    : [...(own ? [] : ['Membership']), 'Student identifier', 'Enrollment status', 'Enrolled', ...(admin ? ['Withdrawn'] : [])]
  return <section className="cw-records" aria-labelledby={`course-${kind}-heading`}>
    <h2 id={`course-${kind}-heading`}>{title}</h2>
    <p className="im-caption">{admin ? 'Current records and retained history. No changes can be made here.' : own ? 'Only your own active enrollment is shown.' : assignment ? 'Your current teaching assignment only.' : 'Active enrollments in this authorized offering. Student names and emails are unavailable.'}</p>
    <div aria-live="polite" aria-busy={status === 'loading'}>
      {status === 'idle' || status === 'loading' ? <InstitutionState title={`Loading ${assignment ? 'teaching assignments' : 'enrollments'}`} loading>Checking current course access and records.</InstitutionState>
        : status === 'error' ? <InstitutionState title={`${assignment ? 'Teaching assignments' : 'Enrollment records'} unavailable`} onRetry={() => store.loadPage(kind)}>{error}</InstitutionState>
          : page.count === 0 ? <InstitutionState title={assignment ? 'No teaching assignments' : 'No enrollment records'}>No records were returned for this authorized offering. Academic registration and teaching allocations are managed by your institution.</InstitutionState>
            : <div className="im-table-wrap"><table className="im-table ia-table cw-table"><caption className="ed-sr-only">{title}. Timestamps shown in UTC.</caption><thead><tr>{columns.map(column => <th key={column} scope="col">{column}</th>)}</tr></thead><tbody>{page.results.map(row => <tr key={row.id}>
              {assignment ? <><th scope="row" className="im-username">Membership {row.membership}</th><td data-label="Assignment status"><StatusBadge value={row.status} /></td><td data-label="Assigned"><DateValue value={row.assigned_at} /></td><td data-label="Revoked"><DateValue value={row.revoked_at} /></td></>
                : <>{!own && <th scope="row" className="im-username">Membership {row.membership}</th>}{own ? <th scope="row" className="im-username">{row.student_identifier || 'Not recorded'}</th> : <td data-label="Student identifier">{row.student_identifier || 'Not recorded'}</td>}<td data-label="Enrollment status"><StatusBadge value={row.status} /></td><td data-label="Enrolled"><DateValue value={row.enrolled_at} /></td>{admin && <td data-label="Withdrawn"><DateValue value={row.withdrawn_at} /></td>}</>}
            </tr>)}</tbody></table></div>}
    </div>
    {page && <nav className="iw-pagination" aria-label={`${title} pages`}><p>{page.count} {assignment ? 'assignment' : 'enrollment'} {page.count === 1 ? 'record' : 'records'} · 20 per page · Page {page.page}</p><div><button className="ed-button" disabled={page.previous === null} onClick={() => store.loadPage(kind, page.previous)}>Previous</button><button className="ed-button" disabled={page.next === null} onClick={() => store.loadPage(kind, page.next)}>Next</button></div></nav>}
  </section>
}

export default function CourseWorkspace() {
  const { offeringId } = useParams()
  const { owner, overview, selected, workspaceStatus } = useInstitutions()
  const unifiedTeacher = import.meta.env.VITE_EDUPULSE_V3_TEACHER === '1' && workspaceStatus === 'ready' &&
    overview?.onboarding && selected?.institutional_role === 'teacher'
  const unifiedStudent = import.meta.env.VITE_EDUPULSE_V3_STUDENT === '1' && workspaceStatus === 'ready' &&
    overview?.onboarding && selected?.institutional_role === 'student'
  const awardModeUrl = !unifiedTeacher && !unifiedStudent && import.meta.env.EDUPULSE_AWARD === true && import.meta.env.VITE_EDUPULSE_AWARD_ADMIN_V2 === '1' &&
    workspaceStatus === 'ready' && (overview?.code === 'AWARD-EP003' || overview?.onboarding) &&
    ['teacher', 'student'].includes(selected?.institutional_role) && /^[1-9]\d*$/.test(offeringId)
    ? '/institutions/' + overview.id + '/offerings/' + offeringId + '/award-workspace-mode/' : null
  const [mode, setMode] = useState(null)
  useEffect(() => {
    if (!awardModeUrl) return
    const controller = new AbortController()
    api.get(awardModeUrl, { signal: controller.signal }).then(({ data }) => setMode({ url: awardModeUrl, value: data.mode }))
      .catch(() => { if (!controller.signal.aborted) setMode({ url: awardModeUrl, value: 'unavailable' }) })
    return () => controller.abort()
  }, [awardModeUrl, owner])
  if (unifiedTeacher && /^[1-9]\d*$/.test(offeringId) && Number.isSafeInteger(Number(offeringId))) {
    return <V3TeacherCourse key={`${owner}:${overview.id}:${selected.membership_id}:${offeringId}`} institution={overview} offeringId={offeringId} />
  }
  if (unifiedStudent && /^[1-9]\d*$/.test(offeringId) && Number.isSafeInteger(Number(offeringId))) {
    return <V3StudentCourse key={`${owner}:${overview.id}:${selected.membership_id}:${offeringId}`} institution={overview} offeringId={offeringId} />
  }
  if (awardModeUrl && mode?.url !== awardModeUrl) return <InstitutionState title="Verifying course access" loading />
  if (awardModeUrl && mode.value === 'unavailable') return <InstitutionState title="Course workspace unavailable">Choose from your current authorized offerings.</InstitutionState>
  if (awardModeUrl && mode.value === 'local') return <StaffCourseWorkspace />
  if (awardModeUrl && mode.value === 'managed' && selected?.institutional_role === 'teacher') return <StaffCourseWorkspace />
  if (workspaceStatus === 'ready' && selected?.institutional_role === 'student') {
    if (!/^[1-9]\d*$/.test(offeringId) || !Number.isSafeInteger(Number(offeringId))) {
      return <InstitutionState title="Course unavailable">Choose one of your enrolled courses.</InstitutionState>
    }
    return <StudentCourse key={`${owner}:${overview.id}:${selected.membership_id}:${offeringId}`} institution={overview}
      offeringId={offeringId} preferAward={mode?.value !== 'managed'} />
  }
  if (import.meta.env.VITE_EDUPULSE_MANAGED_MOODLE_IMPORT === '1' &&
      workspaceStatus === 'ready' && overview?.code !== 'AWARD-EP003' &&
      selected?.institutional_role === 'teacher') return <StaffCourseWorkspace />
  if (import.meta.env.EDUPULSE_AWARD === true && workspaceStatus === 'ready' &&
      selected?.institutional_role === 'teacher' && /^[1-9]\d*$/.test(offeringId)) {
    return <AwardTeacherCourse key={offeringId} institution={overview.id} offering={offeringId} />
  }
  return <StaffCourseWorkspace />
}

function StaffCourseWorkspace() {
  const { offeringId } = useParams()
  const id = /^[1-9]\d*$/.test(offeringId) && Number.isSafeInteger(Number(offeringId)) ? Number(offeringId) : null
  const { owner, selected, overview, workspaceStatus, invalidateAccess } = useInstitutions()
  const role = selected?.institutional_role
  const allowed = workspaceStatus === 'ready' && overview?.status === 'active' && ['institution_admin', 'teacher', 'student'].includes(role)
  const scope = allowed ? `${owner}:${overview.id}:${selected.membership_id}:${role}:${id}` : null
  const store = useMemo(() => createCourseStore(courseService, invalidateAccess), [invalidateAccess])
  const state = useSyncExternalStore(store.subscribe, store.getSnapshot), heading = useRef(null), focused = useRef(null)
  useEffect(() => {
    if (scope && id) store.start(scope, { institution: overview.id, offering: id, membership: selected.membership_id, role })
    else store.reset()
    return () => store.reset()
  }, [scope, id, overview?.id, selected?.membership_id, role, store])
  useEffect(() => {
    if (!scope || !id) return
    const refresh = () => { if (!document.hidden) store.refresh() }
    const visibility = () => { if (document.hidden) store.suspend(); else refresh() }
    window.addEventListener('focus', refresh)
    document.addEventListener('visibilitychange', visibility)
    const timer = setInterval(refresh, 30000)
    return () => { window.removeEventListener('focus', refresh); document.removeEventListener('visibilitychange', visibility); clearInterval(timer) }
  }, [scope, id, store])
  useEffect(() => { if (state.status === 'ready' && state.scope === scope && focused.current !== scope) { heading.current?.focus(); focused.current = scope } }, [state.status, state.scope, scope])
  if (!id) return <InstitutionState title="Course unavailable">Choose an offering from the authorized course directory.</InstitutionState>
  if (!allowed || state.scope !== scope || ['idle', 'loading'].includes(state.status)) return <InstitutionState title="Verifying course access" loading>Retrieving current academic information and authorized records.</InstitutionState>
  if (state.status !== 'ready') return <InstitutionState title="Course workspace unavailable" onRetry={() => store.refresh()}>{state.error || 'Choose from your current authorized offerings.'}</InstitutionState>
  const { offering, term } = state
  if (import.meta.env.EDUPULSE_REVIEW_SHOWCASE === true && role === 'teacher') {
    return <CourseIntelligence key={scope} institutionId={overview.id} offering={offering} term={term} heading={heading} />
  }
  return <section className="im-members cw-workspace" aria-labelledby="course-heading">
    <Link className="ed-text-button cw-back" to={`/institutions/${overview.id}/offerings`}>Back to {role === 'institution_admin' ? 'course offerings' : 'my courses'}</Link>
    <header className="iw-heading"><p className="iw-eyebrow">INSTITUTION / {rolePresentation(role).label.toUpperCase()} · {overview.name}</p><h1 ref={heading} id="course-heading" tabIndex={-1}>{offering.course_code} · {offering.section}</h1><p>{offering.title}</p></header>
    <section className="ed-card cw-identity" aria-label="Academic offering information">
      <div><h2>Academic term</h2>{term ? <><p><strong>{term.code}</strong> · {term.name}</p><p><DateValue value={term.start_date} dateOnly /> – <DateValue value={term.end_date} dateOnly /></p><StatusBadge value={term.status} /></> : <><p>{state.termError}</p><button className="ed-button" onClick={() => store.refresh()}>Retry term information</button></>}</div>
      <div><h2>Offering</h2><p>Section {offering.section}</p><StatusBadge value={offering.status} /><p className="im-caption">Created <DateValue value={offering.created_at} /> · Updated <DateValue value={offering.updated_at} /></p></div>
    </section>
    <p className="iw-notice">Read-only academic records. Registration and teaching allocations are managed by your institution. This workspace does not change accounts, memberships, assignments or enrollments.</p>
    <button className="ed-button cw-refresh" onClick={() => store.refresh()}>Refresh course records</button>
    {role !== 'student' && <Records kind="assignments" state={state.assignments} role={role} store={store} />}
    <Records kind="enrollments" state={state.enrollments} role={role} store={store} />

    {import.meta.env.VITE_INTEGRATED_TEACHER_REVIEW === 'true' && role === 'teacher' &&
      overview.code === 'EDUPULSE-INTEGRATED' && <IntegratedEvidenceQueue key={scope} offeringId={id} />}
    {import.meta.env.VITE_INTEGRATED_IMPORTED_PUBLICATION === 'true' && role === 'teacher' &&
      overview.code === 'EDUPULSE-INTEGRATED' && <ImportedPublicationQueue key={`publication:${scope}`} offeringId={id} courseTitle={offering.title} />}
    {import.meta.env.VITE_EDUPULSE_MANAGED_MOODLE_IMPORT === '1' && role === 'teacher' &&
      <ManagedCourseGrades key={`managed:${scope}`} institution={overview.id} offering={id} />}
    <p className="im-caption">Membership references and student identifiers are shown only where authorized. Data source and synchronization status are not provided by the current academic records.</p>
  </section>
}
