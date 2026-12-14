import PublicRoute from '../components/public/PublicRoute'

export default function NotFound() {
  return <PublicRoute
    showContact
    eyebrow="404 / PAGE NOT FOUND"
    title="We couldn’t find that page."
    description="The address may have changed or been entered incorrectly. Return to the EduPulse homepage to continue."
  />
}
