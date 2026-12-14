import { Fragment } from 'react'
import CalendarTodayOutlined from '@mui/icons-material/CalendarTodayOutlined'
import FlagOutlined from '@mui/icons-material/FlagOutlined'
import HubOutlined from '@mui/icons-material/HubOutlined'
import NotificationsNoneOutlined from '@mui/icons-material/NotificationsNoneOutlined'
import SettingsOutlined from '@mui/icons-material/SettingsOutlined'
import VerifiedUserOutlined from '@mui/icons-material/VerifiedUserOutlined'
import { NavLink, useSearchParams } from 'react-router-dom'
import AppIcon from '../layout/AppIcon'
import { InstitutionBrand } from '../institutions/InstitutionUI'
import './award-workspace-v2.css'
import './award-visual-freeze.css'

const visualFreeze = import.meta.env.VITE_EDUPULSE_AWARD_VISUAL_FREEZE === '1'

const destinationIcons = {
  '/admin/structure': HubOutlined,
  '/admin/access': VerifiedUserOutlined,
  '/goals': FlagOutlined,
  '/timetable': CalendarTodayOutlined,
  '/reminders': NotificationsNoneOutlined,
  '/notification-preferences': SettingsOutlined,
}

function DestinationIcon({ path, fallback }) {
  const Icon = visualFreeze ? destinationIcons[path] : null
  return Icon ? <Icon className="aw-freeze-nav-icon" aria-hidden="true" /> : <AppIcon name={fallback} />
}

export function WorkspaceRail({ items, institution, collapsed, onToggle, role = 'teacher' }) {
  const [params] = useSearchParams()
  const checkpoint = params.get("checkpoint")
  return <aside className="iw-sidebar aw2-rail" aria-label={role === 'administrator' ? 'Administrator workspace' : role === 'student' ? 'Student workspace' : 'Teacher workspace'}>
    <div className="aw2-rail-brand">
      <InstitutionBrand />
      <button type="button" className="aw2-rail-toggle" aria-expanded={!collapsed}
        aria-controls="award-role-navigation" aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
        onClick={onToggle}><AppIcon name="chevron" /></button>
    </div>
    <nav id="award-role-navigation" className="aw2-rail-nav" aria-label="Institutional navigation">
      <span className="aw2-rail-label">{role === 'administrator' ? 'Administration' : role === 'student' ? 'Learning' : 'Teaching'}</span>
      {items.map(({ label, path, icon, group }, index) => <Fragment key={label}>
        {group && group !== items[index - 1]?.group && <span className="aw2-rail-label aw2-rail-group">{group}</span>}
        <NavLink to={`/institutions/${institution}${path}${checkpoint ? "?" + new URLSearchParams({ checkpoint }) : ""}`}
        title={collapsed ? label : undefined} aria-label={label} end={!path}
        className={({ isActive }) => isActive ? 'aw2-rail-link is-current' : 'aw2-rail-link'}>
        <DestinationIcon path={path} fallback={icon ?? (path === '/offerings' ? 'reports' : 'dashboard')} />
        <span>{label}</span>
      </NavLink></Fragment>)}
    </nav>
  </aside>
}

export function WorkspaceMetrics({ items }) {
  return <dl className="aw2-metrics">
    {items.map(({ label, value, detail }) => <div key={label} className="aw2-metric">
      <dt>{label}</dt><dd>{value}</dd><span>{detail}</span>
    </div>)}
  </dl>
}

export function WorkspaceSectionLinks({ sections, label = 'Report sections' }) {
  return <nav className="aw2-section-links" aria-label={label}>
    {sections.map(([id, label]) => <a key={id} href={`#${id}`}>{label}</a>)}
  </nav>
}
