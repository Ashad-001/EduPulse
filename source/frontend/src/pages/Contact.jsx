import PublicRoute from '../components/public/PublicRoute'

export default function Contact() {
  return <PublicRoute
    eyebrow="EDUPULSE / CONTACT"
    title="Contact and access"
    description="EduPulse is a research prototype. A public contact address or message form is currently unavailable."
  >
    <section className="ed-card ep-route-panel" aria-labelledby="access-guidance">
      <h2 id="access-guidance">Questions about institutional access?</h2>
      <p>If your institution has introduced you to EduPulse, ask your institutional administrator about membership and course access. Use the contact details your institution has provided.</p>
      <p>Already have an account? Sign in to see the institutions available to you.</p>
    </section>
  </PublicRoute>
}
