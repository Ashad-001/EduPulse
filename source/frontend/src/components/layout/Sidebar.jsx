import { useEffect, useRef } from 'react'
import { Link, NavLink } from 'react-router-dom'
import AppIcon from './AppIcon'
import useAuth from '../../hooks/useAuth'

const items = ['Dashboard', 'Predictions', 'Reports', 'Research Lab', 'Institutions', 'Profile']
export default function Sidebar({ isMobileOpen, onClose }) {
  const dialog = useRef(null)
  const { logout } = useAuth()
  useEffect(() => {
    if (isMobileOpen && !dialog.current.open) dialog.current.showModal()
    if (!isMobileOpen && dialog.current.open) dialog.current.close()
  }, [isMobileOpen])
  const content = mobile => <>
    <div className="ed-side-brand"><Link to="/" className="ed-brand" aria-label="EduPulse public website"><AppIcon name="pulse" /><span>EduPulse</span></Link>{mobile && <button autoFocus className="ed-icon-button" onClick={onClose} aria-label="Close navigation">×</button>}</div>
    <p className="ed-workspace-label">WORKSPACE</p>
    <nav aria-label={mobile ? 'Mobile workspace' : 'Workspace'}>{items.map(label => <NavLink key={label} to={label === 'Research Lab' ? '/research' : '/' + label.toLowerCase()} className={({ isActive }) => 'ed-nav-link' + (isActive ? ' ed-nav-active' : '')} title={label} onClick={mobile ? onClose : undefined}><AppIcon name={label === 'Research Lab' ? 'pulse' : label === 'Institutions' ? 'dashboard' : label.toLowerCase()} /><span>{label}</span></NavLink>)}</nav>
    <div className="ed-side-footer"><p>RESEARCH PROTOTYPE</p><p>Evidence before confidence.<br />Not institutional validation.</p>{mobile && <button className="ed-button" onClick={logout}>Sign out</button>}</div>
  </>
  return <>
    <aside className="ed-sidebar">{content(false)}</aside>
    <dialog id="ed-mobile-navigation" ref={dialog} className="ed-drawer" aria-label="Workspace navigation" onCancel={onClose} onClose={onClose} onClick={event => { if (event.target === dialog.current) { const rect = dialog.current.getBoundingClientRect(); if (event.clientX > rect.right) onClose() } }}>{content(true)}</dialog>
  </>
}
