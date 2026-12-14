import { Navigate, useLocation } from 'react-router-dom'

import LoadingOverlay from '../ui/LoadingOverlay'
import useAuth from '../../hooks/useAuth'

const ProtectedRoute = ({ children }) => {
  const { isAuthenticated, isLoading } = useAuth()
  const location = useLocation()

  if (isLoading) {
    return <LoadingOverlay fullscreen message="Authenticating..." />
  }

  if (!isAuthenticated) {
    return <Navigate to="/login" replace state={{ from: location }} />
  }

  return children
}

export default ProtectedRoute
