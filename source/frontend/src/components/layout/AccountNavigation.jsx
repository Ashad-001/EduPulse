import { NavLink, useLocation } from 'react-router-dom'
import useAuth from '../../hooks/useAuth'

export default function AccountNavigation({ onSwitchInstitution, showProfile = false, institutionRole }) {
  const { logout, user } = useAuth()
  const displayName = [user?.first_name, user?.last_name].filter(Boolean).join(' ').trim()
  const accountName = displayName || user?.username
  const { key } = useLocation()
  return <details key={key} className="ed-account-menu" onKeyDown={event => {
    if (event.key === 'Escape' && event.currentTarget.open) {
      event.currentTarget.open = false
      event.currentTarget.querySelector('summary').focus()
    }
  }}>
        <summary className="ed-button" aria-label="Account">
      {institutionRole && accountName ? <><span className="aw2-account-icon" aria-hidden="true">
        {accountName.split(/\s+/).slice(0, 2).map(part => part[0]).join('').toUpperCase()}
      </span><span className="aa-account-identity"><strong>{accountName}</strong><small>{institutionRole}</small></span></> :
        showProfile && displayName ? <><span className="aw2-account-icon" aria-hidden="true">{displayName.slice(0, 1)}</span>{displayName}</> : 'Account'}
    </summary>
    <div className="ed-account-panel">
      {institutionRole && accountName && <p className="aa-account-detail">{accountName}<small>{institutionRole}</small></p>}
      <nav aria-label="Account navigation">
        <NavLink end to="/institutions" onClick={onSwitchInstitution}>{onSwitchInstitution ? 'Switch institution' : 'Institutions'}</NavLink>
        <NavLink to="/profile">Profile</NavLink>
      </nav>
      <nav aria-label="Research"><NavLink to="/research">Research Lab</NavLink></nav>
      <button type="button" onClick={logout}>Sign out</button>
    </div>
  </details>
}
