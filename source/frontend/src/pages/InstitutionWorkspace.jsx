import { WorkspaceRail } from '../components/award/AwardWorkspaceV2'
import { AwardSyncControl } from '../components/award/AwardSync'
import { AwardTeacherHome } from '../components/award/AwardTeacher'

import { navigation as adminNavigation } from '../components/award/awardAdmin.mjs'
import { lazy, useEffect, useRef, useState } from 'react'
import { Link, NavLink, Navigate, useLocation, useNavigate, useOutlet, useParams } from 'react-router-dom'
import { DEMO_MODE } from '../demoMode'
import AccountNavigation from '../components/layout/AccountNavigation'
import useInstitutions from '../context/InstitutionContext'
import { rolePresentation } from '../services/institutionData'
import InstitutionDashboard from './InstitutionDashboard'
import { TeacherCommandCenter } from './TeacherCommand'
import { StudentCommandCenter } from './StudentWorkspace'
import { InboxLink } from './TeacherNotifications'
import AppIcon from '../components/layout/AppIcon'
import { InstitutionBrand, InstitutionState } from '../components/institutions/InstitutionUI'
import '../components/layout/edupulse-shell.css'
import '../components/institutions/institutional.css'

const AwardAdmin = lazy(() => import('../components/award/AwardAdmin.jsx'))

export default function InstitutionWorkspace() {
  const { institutionId } = useParams()
  const id = /^[1-9]\d*$/.test(institutionId) && Number.isSafeInteger(Number(institutionId)) ? Number(institutionId) : null
  const { owner, requestedId, selected, overview, workspaceStatus, workspaceError, select, clearSelection, loadPage } = useInstitutions()

  const navigate = useNavigate()
  const outlet = useOutlet()
  const { pathname } = useLocation()
  const [mobile, setMobile] = useState(false)
  const [railPreference, setRailPreference] = useState(null)
  const [compactRail, setCompactRail] = useState(() => window.matchMedia('(max-width: 1023px)').matches)
  const railCollapsed = railPreference ?? compactRail
  const drawer = useRef(null), menu = useRef(null), heading = useRef(null)
  const focusedInstitution = useRef(null)
  const current = requestedId === id
  const ready = current && workspaceStatus === 'ready'
  const basePresentation = ready ? rolePresentation(selected.institutional_role) : null
  const awardAdmin = import.meta.env.EDUPULSE_AWARD === true && import.meta.env.VITE_EDUPULSE_AWARD_ADMIN_V2 === '1' &&
    selected?.institutional_role === 'institution_admin' && selected?.code === 'AWARD-EP003'
  const presentation = awardAdmin ? { ...basePresentation, navigation: adminNavigation } : import.meta.env.EDUPULSE_AWARD === true && selected?.institutional_role === 'student' && basePresentation
    ? { ...basePresentation, navigation: [...basePresentation.navigation, { label: 'My goals', path: '/goals' },
        ...(import.meta.env.VITE_EDUPULSE_AWARD_SCHEDULE === '1' ? [
          { label: 'Timetable', path: '/timetable', icon: 'dashboard' },
          { label: 'Reminders', path: '/reminders', icon: 'reports' },
          { label: 'Notification preferences', path: '/notification-preferences', icon: 'profile' },
        ] : [])] }
    : basePresentation
  const teacherShowcase = import.meta.env.EDUPULSE_REVIEW_SHOWCASE === true && selected?.institutional_role === 'teacher'
  const awardTeacher = import.meta.env.EDUPULSE_AWARD === true && selected?.institutional_role === 'teacher'
  const awardStudent = import.meta.env.EDUPULSE_AWARD === true && selected?.institutional_role === 'student'
  const awardShell = awardTeacher || awardStudent || awardAdmin
  const awardLocation = pathname.includes('/students/') ? 'Assigned courses / Learner report'
    : pathname.includes('/offerings') ? 'Assigned courses' : 'Dashboard'
  useEffect(() => {
    if (!awardShell) return
    const width = window.matchMedia('(max-width: 1023px)')
    const sync = () => setCompactRail(width.matches)
    sync()
    width.addEventListener('change', sync)
    return () => width.removeEventListener('change', sync)
  }, [awardShell])
  const notificationRoute = teacherShowcase && pathname.replace(/\/$/, '') === `/institutions/${id}/notifications`
  const activePage = presentation?.navigation.find(item => item.path && (pathname.replace(/\/$/, '') === `/institutions/${id}${item.path}` || item.path === '/offerings' && pathname.startsWith(`/institutions/${id}/offerings/`)))
  const previewPath = `/institutions/${id}/intelligence-preview`
  const preview = DEMO_MODE && pathname.replace(/\/$/, '') === previewPath
  useEffect(() => { if (owner !== null) select(id); return clearSelection }, [owner, id, select, clearSelection])
  useEffect(() => {
    if (current && workspaceStatus === 'access-lost') navigate('/institutions', { replace: true })
  }, [current, workspaceStatus, navigate])
  useEffect(() => {
    const refresh = () => { if (!document.hidden) select(id, { background: true }) }
    window.addEventListener('focus', refresh)
    document.addEventListener('visibilitychange', refresh)
    const timer = setInterval(refresh, 30000)
    return () => { window.removeEventListener('focus', refresh); document.removeEventListener('visibilitychange', refresh); clearInterval(timer) }
  }, [id, select])
  useEffect(() => { if (ready && focusedInstitution.current !== id) { heading.current?.focus(); focusedInstitution.current = id } }, [ready, id])
  useEffect(() => {
    if (mobile && !drawer.current.open) drawer.current.showModal()
    if (!mobile && drawer.current.open) drawer.current.close()
  }, [mobile])
  const closeDrawer = () => { setMobile(false); menu.current?.focus() }
  const navigation = isMobile => <>
    <div className="iw-brand-row"><InstitutionBrand />{isMobile && <button className="ed-icon-button" autoFocus aria-label="Close navigation" onClick={closeDrawer}>×</button>}</div>
    <p className="iw-eyebrow">INSTITUTIONAL WORKSPACE</p>

    {presentation && <><span className="iw-role">{presentation.label}</span><nav aria-label={isMobile ? 'Mobile institutional navigation' : 'Institutional navigation'}>{presentation.navigation.map(item => <NavLink key={item.label} end={item.path === ''} className={({ isActive }) => `ed-nav-link${isActive ? ' ed-nav-active' : ''}`} to={`/institutions/${id}${item.path}`} onClick={isMobile ? closeDrawer : undefined}><AppIcon name={item.icon ?? "dashboard"} /><span>{teacherShowcase && item.path === '' ? 'Command center' : item.label}</span></NavLink>)}
      {teacherShowcase && (!isMobile || mobile) && <InboxLink key={`${owner}:${id}:${selected.membership_id}`}
        root={`/institutions/${id}`} onClick={isMobile ? closeDrawer : undefined} />}
    </nav></>}

  </>
  return <div className={awardShell ? "ed-shell iw-shell aw2-shell" : "ed-shell iw-shell"}
    data-rail-collapsed={awardShell && railCollapsed ? "" : undefined}>
    <a href="#institution-overview" className="ed-skip">Skip to workspace content</a>
    {awardShell ? <WorkspaceRail role={awardAdmin ? 'administrator' : awardStudent ? 'student' : 'teacher'} items={presentation?.navigation ?? []} institution={id}
      collapsed={railCollapsed} onToggle={() => setRailPreference(!railCollapsed)} />
      : <aside className="iw-sidebar">{navigation(false)}</aside>}
    <dialog ref={drawer} id="institution-navigation" className="ed-drawer iw-drawer" aria-label="Institution navigation" onCancel={closeDrawer} onClose={() => setMobile(false)}>{navigation(true)}</dialog>
    <div className="iw-workspace">
      <header className="iw-topbar"><button ref={menu} className="ed-icon-button iw-menu" aria-label="Open institution navigation" aria-expanded={mobile} aria-controls="institution-navigation" onClick={() => setMobile(true)}><AppIcon name="menu" /></button><p>{awardTeacher ? `Teaching / ${awardLocation}` : awardStudent ? (pathname.includes('/offerings') ? 'Learning / My courses' : activePage?.label ? 'Learning / ' + activePage.label : 'Learning / Dashboard') : ready ? `Institution / ${notificationRoute ? 'Notifications' : preview ? 'Intelligence Preview' : activePage?.label ?? (teacherShowcase ? 'Command center' : overview.name)}` : 'Institution workspace'}</p><AccountNavigation onSwitchInstitution={() => loadPage(1)} showProfile={awardShell} /></header>
      <main id="institution-overview" className="iw-content" aria-busy={!current || workspaceStatus === 'loading'}>
        {!ready ? current && workspaceStatus === 'error' ? <InstitutionState title="Workspace unavailable" onRetry={() => select(id)}>{workspaceError}</InstitutionState> : <InstitutionState title="Verifying institutional access" loading>Checking your current membership before loading this workspace.</InstitutionState>
          : outlet ? (activePage || preview || notificationRoute || awardAdmin && pathname.startsWith(`/institutions/${id}/admin/`)) ? outlet : <Navigate to={`/institutions/${id}`} replace /> : awardAdmin ? <AwardAdmin key={id} /> : import.meta.env.EDUPULSE_AWARD === true && selected.institutional_role === 'teacher'
            ? <AwardTeacherHome key={id} institution={id} /> : teacherShowcase
            ? <TeacherCommandCenter key={`${owner}:${id}:${selected.membership_id}`} institution={overview} heading={heading} />
            : selected.institutional_role === 'student'
              ? <StudentCommandCenter key={`${owner}:${id}:${selected.membership_id}`} institution={overview} heading={heading} previewPath={DEMO_MODE ? previewPath : null} />
              : <>{import.meta.env.EDUPULSE_AWARD === true && import.meta.env.VITE_EDUPULSE_AWARD_SYNC === "1" && selected.institutional_role === "institution_admin" && <AwardSyncControl key={id} institution={id} />}{DEMO_MODE && <Link className="ed-button" to={previewPath}>Open Intelligence Preview</Link>}<InstitutionDashboard
              key={`${owner}:${id}:${selected.membership_id}:${selected.institutional_role}`}
              institution={overview} membership={selected} heading={heading} recheckAccess={select}
            /></>}
        <p className="ed-sr-only" role="status">{ready ? 'Institution workspace loaded' : current && workspaceStatus === 'error' ? 'Workspace loading failed' : 'Verifying institutional access'}</p>
      </main>
    </div>
  </div>
}
