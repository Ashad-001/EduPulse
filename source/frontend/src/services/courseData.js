import { parsePage } from './institutionData.js'
import { parseOffering, parseTerm } from './academicData.js'

const resources = { assignments: 'teacher-assignments', enrollments: 'enrollments' }
const id = value => Number.isSafeInteger(value) && value > 0
const timestamp = value => typeof value === 'string' && /^\d{4}-\d{2}-\d{2}T/.test(value) && Number.isFinite(Date.parse(value))
const invalid = () => { throw new Error('Course data is unavailable: invalid API response or scope.') }
const participant = scope => ['teacher', 'student'].includes(scope.role)

function validateScope(scope, kind) {
  if (!scope || !id(scope.institution) || !id(scope.offering) || !id(scope.membership) || !['institution_admin', 'teacher', 'student'].includes(scope.role)) invalid()
  if (kind && (!Object.hasOwn(resources, kind) || kind === 'assignments' && scope.role === 'student')) invalid()
}

export function parseParticipation(kind, row, scope) {
  validateScope(scope, kind)
  if (!row || !id(row.id) || row.course_offering !== scope.offering || !id(row.membership)) invalid()
  const assignment = kind === 'assignments'
  const started = assignment ? 'assigned_at' : 'enrolled_at', ended = assignment ? 'revoked_at' : 'withdrawn_at'
  const terminal = assignment ? 'revoked' : 'withdrawn'
  if (!(assignment ? ['active', 'revoked'] : ['active', 'withdrawn', 'completed']).includes(row.status) || !timestamp(row[started]) || !(row[ended] === null || timestamp(row[ended])) || (row.status === terminal) !== (row[ended] !== null)) invalid()
  if (participant(scope) && (row.status !== 'active' || (assignment || scope.role === 'student') && row.membership !== scope.membership)) invalid()
  if (!assignment && !(row.student_identifier === null || typeof row.student_identifier === 'string' && [...row.student_identifier].length <= 64)) invalid()
  return { id: row.id, course_offering: row.course_offering, membership: row.membership, status: row.status,
    ...(assignment ? {} : { student_identifier: row.student_identifier }), [started]: row[started], [ended]: row[ended] }
}

// Read-only institutional API boundary. No provider, synchronization or mutation
// logic belongs here; a future connector must populate server-authorized records.
export function createCourseService(client) {
  const root = scope => { validateScope(scope); return `/institutions/${scope.institution}/` }
  return {
    async offering(scope, { signal } = {}) {
      const { data } = await client.get(root(scope) + `offerings/${scope.offering}/`, { signal })
      const offering = parseOffering(data)
      if (offering.id !== scope.offering || participant(scope) && !['planned', 'open'].includes(offering.status)) invalid()
      return offering
    },
    async term(scope, termId, { signal } = {}) {
      if (!id(termId)) invalid()
      const { data } = await client.get(root(scope) + `terms/${termId}/`, { signal })
      const term = parseTerm(data)
      if (term.id !== termId || participant(scope) && !['planned', 'open'].includes(term.status)) invalid()
      return term
    },
    async list(kind, scope, page = 1, { signal } = {}) {
      validateScope(scope, kind)
      if (!id(page)) invalid()
      const path = root(scope) + resources[kind] + '/', filters = { course_offering: scope.offering }
      const { data } = await client.get(path, { params: { page, page_size: 20, ...filters }, signal })
      return parsePage(data, path, row => parseParticipation(kind, row, scope), { page, filters, baseURL: client.defaults.baseURL })
    }
  }
}
