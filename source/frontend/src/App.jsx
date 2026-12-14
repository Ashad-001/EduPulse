import { Suspense, lazy } from 'react'
import { Navigate, Route, Routes, useLocation } from 'react-router-dom'

import LoadingOverlay from './components/ui/LoadingOverlay'
import ErrorBoundary from './components/ui/ErrorBoundary'
import ProtectedRoute from './components/layout/ProtectedRoute'
import AppLayout from './components/layout/AppLayout'
import Login from './pages/Login'
import Register from './pages/Register'
import { InstitutionProvider } from './context/InstitutionContext'
import { DEMO_MODE } from './demoMode'
import './demo.css'
const EvidenceThread = lazy(() => import('./pages/EvidenceThread'))
const Contact = lazy(() => import('./pages/Contact'))


const ResearchLab = lazy(() => import('./pages/ResearchLab'))
const Predictions = lazy(() => import('./pages/Predictions'))
const Reports = lazy(() => import('./pages/Reports'))
const ReportDetail = lazy(() => import('./pages/ReportDetail'))
const Profile = lazy(() => import('./pages/Profile'))
const NotFound = lazy(() => import('./pages/NotFound'))
const Institutions = lazy(() => import('./pages/Institutions'))
const ActivateInstitutionAccount = lazy(() => import('./pages/ActivateInstitutionAccount'))
const AwardAdmin = import.meta.env.EDUPULSE_AWARD === true && import.meta.env.VITE_EDUPULSE_AWARD_ADMIN_V2 === '1' ? lazy(() => import('./components/award/AwardAdmin.jsx')) : null
const InstitutionWorkspace = lazy(() => import('./pages/InstitutionWorkspace'))
const InstitutionMembers = lazy(() => import('./pages/InstitutionMembers'))
const InstitutionAcademics = lazy(() => import('./pages/InstitutionAcademics'))
const CourseWorkspace = lazy(() => import('./pages/CourseWorkspace'))
const V3Learner = lazy(() => import('./pages/V3Teacher').then(module => ({ default: module.V3Learner })))
const V3Assistant = import.meta.env.VITE_EDUPULSE_V3_ASSISTANT === '1'
  ? lazy(() => import('./pages/V3Assistant')) : null
const AwardStudentReport = import.meta.env.EDUPULSE_AWARD === true
  ? lazy(() => import('./components/award/AwardStudentReport')) : null
const AwardGoals = AwardStudentReport ? lazy(() => import('./components/award/AwardGoals')) : null
const AwardSchedule = AwardStudentReport && import.meta.env.VITE_EDUPULSE_AWARD_SCHEDULE === '1'
  ? lazy(() => import('./components/award/AwardSchedule.jsx')) : null
const TeacherStudent = import.meta.env.EDUPULSE_REVIEW_SHOWCASE === true
  ? lazy(() => import('./pages/TeacherStudent')) : null
const TeacherNotifications = TeacherStudent ? lazy(() => import('./pages/TeacherNotifications')) : null
const InstitutionMoodle = lazy(() => import('./pages/InstitutionMoodle'))

const IntelligencePreview = DEMO_MODE ? lazy(() => import('./pages/IntelligencePreview')) : null

function DashboardRedirect() {
  const { search, hash } = useLocation()
  return <Navigate to={{ pathname: '/institutions', search, hash }} replace />
}

function App() {
  const { pathname } = useLocation()
  const preview = /^\/institutions\/\d+\/intelligence-preview\/?$/i.test(pathname)
  let demoNotice = 'EduPulse demo · Fictional institution and records'
  if (preview) demoNotice = 'Demo only · All scenarios and signals are fictional'
  if (/^\/research\/?$/i.test(pathname)) demoNotice = 'EduPulse demo · Public UCI research'
  const studentShowcase = import.meta.env.EDUPULSE_STUDENT_SHOWCASE === true
  return (
    <Suspense fallback={<LoadingOverlay fullscreen message="Preparing dashboard..." />}>
      <ErrorBoundary>
      <div className={DEMO_MODE || studentShowcase ? 'layout-wrapper demo-layout' : 'layout-wrapper'}>
      {DEMO_MODE && <div className="demo-indicator" role="note">{demoNotice}</div>}
      {studentShowcase && <div className="demo-indicator" role="note">SYNTHETIC DEMONSTRATION DATA</div>}
      <InstitutionProvider>
      <Routes>
        <Route path="/" element={<EvidenceThread />} />
        <Route path="/login" element={<Login />} />
        {import.meta.env.EDUPULSE_AWARD === true && <Route path="/activate" element={<ActivateInstitutionAccount />} />}
        <Route path="/register" element={<Register />} />
        <Route path="/about" element={<Navigate to="/" replace />} />
        <Route path="/contact" element={<Contact />} />
        <Route path="/institutions" element={<ProtectedRoute><Institutions /></ProtectedRoute>} />
        <Route path="/institutions/:institutionId" element={<ProtectedRoute><InstitutionWorkspace /></ProtectedRoute>}>
          {IntelligencePreview && <Route path="intelligence-preview" element={<IntelligencePreview />} />}
          {AwardAdmin && <Route path="admin/*" element={<AwardAdmin />} />}
          <Route path="members" element={<InstitutionMembers />} />
          <Route path="integrations/moodle" element={<InstitutionMoodle />} />
          <Route path="terms" element={<InstitutionAcademics key="terms" kind="terms" />} />
          <Route path="offerings" element={<InstitutionAcademics key="offerings" kind="offerings" />} />
          {import.meta.env.VITE_EDUPULSE_V3_STUDENT === '1' && <Route path="teacher-messages" element={<></>} />}
          <Route path="offerings/:offeringId" element={<CourseWorkspace />} />
          {V3Assistant && <Route path="academic-assistant" element={<V3Assistant />} />}
          {import.meta.env.VITE_EDUPULSE_V3_TEACHER === '1' &&
            <Route path="offerings/:offeringId/learners/:enrollmentId" element={<V3Learner />} />}
          {AwardGoals && <Route path="goals" element={<AwardGoals />} />}
          {AwardGoals && import.meta.env.VITE_EDUPULSE_V3_STUDENT === '1' &&
            <Route path="academic-history" element={<AwardGoals historyOnly />} />}
          {AwardSchedule && <Route path="timetable" element={<AwardSchedule key="timetable" view="timetable" />} />}
          {AwardSchedule && <Route path="reminders" element={<AwardSchedule key="reminders" view="reminders" />} />}
          {AwardSchedule && <Route path="notification-preferences" element={<AwardSchedule key="preferences" view="preferences" />} />}
          {AwardStudentReport && <Route path="offerings/:offeringId/students/:learnerCode" element={<AwardStudentReport />} />}
          {TeacherStudent && <>
            <Route path="notifications" element={<TeacherNotifications />} />
            <Route path="offerings/:offeringId/roster/:enrollmentId" element={<TeacherStudent />} />
            <Route path="offerings/:offeringId/roster/:enrollmentId/evidence/:packetId" element={<TeacherStudent />} />
          </>}
        </Route>
        <Route path="/" element={<AppLayout />}>
          <Route path="dashboard" element={<ProtectedRoute><DashboardRedirect /></ProtectedRoute>} />
          <Route path="research" element={<ProtectedRoute><ResearchLab /></ProtectedRoute>} />
          <Route path="predictions" element={<ProtectedRoute><Predictions /></ProtectedRoute>} />
          <Route path="reports" element={<ProtectedRoute><Reports /></ProtectedRoute>} />
          <Route path="reports/:id" element={<ProtectedRoute><ReportDetail /></ProtectedRoute>} />
          <Route path="profile" element={<ProtectedRoute><Profile /></ProtectedRoute>} />
        </Route>
        <Route path="*" element={<NotFound />} />
      </Routes>
      </InstitutionProvider>
      </div>
      </ErrorBoundary>
    </Suspense>
  )
}

export default App
