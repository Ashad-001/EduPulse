export const navigation = [
  { label: 'Overview', path: '', icon: 'dashboard' },
  { label: 'Academic structure', path: '/admin/structure', icon: 'reports' },
  { label: 'People', path: '/admin/people', icon: 'profile' },
  { label: 'Course offerings', path: '/admin/offerings', icon: 'reports' },
  { label: 'Access and roles', path: '/admin/access', icon: 'profile' },
  { label: 'Integrations', path: '/admin/integrations', icon: 'predictions' },
]

export const roles = { institution_admin: 'Administrator', teacher: 'Teacher', student: 'Student' }
export const accountLabel = person => !person.active ? 'Inactive' : person.sign_in_ready ? 'Sign-in ready' : 'Sign-in not set up'
export const csvTemplate = 'institutional_identifier,first_name,last_name,role\nFICTION-T01,Mina,Example,teacher\nFICTION-S01,Arin,Example,student\n'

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
