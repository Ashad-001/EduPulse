export const navigation = [
  { label: 'Overview', path: '', icon: 'dashboard' },
  { label: 'Academic structure', path: '/admin/structure', icon: 'reports', group: 'Academics' },
  { label: 'Course offerings', path: '/admin/offerings', icon: 'reports', group: 'Academics' },
  { label: 'People', path: '/admin/people', icon: 'profile', group: 'People and access' },
  { label: 'Access and permissions', path: '/admin/access', icon: 'profile', group: 'People and access' },
  { label: 'Integrations', path: '/admin/integrations', icon: 'predictions', group: 'Data sources' },
]

export const roles = { institution_admin: 'Administrator', teacher: 'Teacher', student: 'Student' }
export const accountLabel = person => !person.active ? 'Inactive' : person.sign_in_ready ? 'Sign-in ready' : 'Sign-in not set up'
export const csvTemplate = 'institutional_identifier,first_name,last_name,role\nFICTION-T01,Mina,Example,teacher\nFICTION-S01,Arin,Example,student\n'

export const moodleStatus = {
  unconfigured: 'Not connected', configured: 'Connection test required',
  authenticated: 'Permission review required', authorized: 'Authorized',
  test_failed: 'Connection test failed', disconnected: 'Disconnected',
}

export const auditTime = value => value
  ? new Intl.DateTimeFormat('en-GB', { year: 'numeric', month: 'short', day: 'numeric', hour: '2-digit',
    minute: '2-digit', timeZone: 'UTC', timeZoneName: 'short' }).format(new Date(value))
  : 'Not recorded'

export function matchesPerson(person, query, role = '') {
  return (!role || role === person.role) && [person.name, person.identifier].some(
    value => value?.toLowerCase().includes(query.trim().toLowerCase()),
  )
}

export function errorMessage(error) {
  const body = error.response?.data
  if (typeof body?.detail === 'string') return body.detail
  const errors = Object.values(body ?? {}).flat().filter(value => typeof value === 'string')
  return errors.length ? errors.join(' ') : 'The request could not be completed. Try again.'
}
