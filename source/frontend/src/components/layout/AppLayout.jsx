import { Outlet, useLocation } from 'react-router-dom'
import AccountNavigation from './AccountNavigation'
import { InstitutionBrand } from '../institutions/InstitutionUI'
import './edupulse-shell.css'

export default function AppLayout() {
  const { pathname } = useLocation()
  const section = pathname === '/research' ? 'Research' : pathname === '/profile' ? 'Account settings' : 'Legacy tools'
  return <div className="ed-shell">
    <a href="#ed-main" className="ed-skip">Skip to content</a>
    <header className="ed-topbar ed-section-header">
      <InstitutionBrand />
      <p>{section}</p>
      <AccountNavigation />
    </header>
    <main id="ed-main" className="ed-main ed-legacy" tabIndex={-1}><Outlet /></main>
  </div>
}
