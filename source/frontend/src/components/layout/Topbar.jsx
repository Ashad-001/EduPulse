import { Link, useLocation } from 'react-router-dom'
import useAuth from '../../hooks/useAuth'
import AppIcon from './AppIcon'
export default function Topbar({ expanded, mobile, onToggleDesktop, onToggleSidebar }) {
  const { logout } = useAuth()
  const { pathname } = useLocation()
  const name = pathname.split('/')[1]
  return <header className="ed-topbar">
    <button className="ed-icon-button ed-desktop-toggle" type="button" onClick={onToggleDesktop} aria-label={expanded ? 'Collapse sidebar' : 'Expand sidebar'} aria-expanded={expanded}><AppIcon name="menu" /></button>
    <button className="ed-icon-button ed-mobile-toggle" type="button" onClick={onToggleSidebar} aria-label="Open navigation" aria-expanded={mobile} aria-controls="ed-mobile-navigation"><AppIcon name="menu" /></button>
    <p className="ed-breadcrumb">Workspace / <span>{name}</span></p>
    <Link to="/" className="ed-brand ed-mobile-brand"><AppIcon name="pulse" />EduPulse</Link>
    <div className="ed-account"><Link to="/profile">Profile</Link><button type="button" onClick={logout}>Sign out</button></div>
  </header>
}
