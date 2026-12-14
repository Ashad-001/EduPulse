// Fixed sandbox metadata contract. No credential handling or persistence.
const fail = () => { const error = new Error('Assessment metadata is invalid or incomplete.'); error.name = 'MoodleMetadataInvalid'; throw error }
const id = v => typeof v === 'string' && /^[1-9]\d*$/.test(v)
const text = v => typeof v === 'string' && v.trim() && v.length <= 255 && !/[<>\x00-\x1f\x7f]/.test(v)
const integer = v => Number.isSafeInteger(v) && v >= 0
const number = v => typeof v === 'number' && Number.isFinite(v) && v >= 0
const date = v => integer(v) && v <= 8640000000000
function observed(v, valid) {
  if (!v || typeof v !== 'object' || Array.isArray(v)) fail()
  if (v.state === 'absent' && Object.keys(v).length === 1) return { state: 'absent' }
  if (v.state === 'null' && v.value === null && Object.keys(v).length === 2) return { state: 'null', value: null }
  if (v.state === 'value' && Object.keys(v).length === 2 && valid(v.value)) return { state: 'value', value: v.value }
  fail()
}
function fields(source, definitions) {
  if (!source || typeof source !== 'object') fail()
  return Object.fromEntries(Object.entries(definitions).map(([key, valid]) => [key, observed(source[key], valid)]))
}
export function parseMoodleMetadata(data, institutionId) {
  if (institutionId !== 1 || data?.institution?.id !== institutionId || data.institution.code !== 'EDUPULSE-DEMO' ||
      data.provider !== 'moodle' || data.metadata_only !== true || data.persisted !== false || data.import_status !== 'not_enabled' ||
      data.course_id !== '2' || data.source?.id !== 1 || data.source.namespace !== 'moodle-local-sandbox' ||
      data.bound_offering?.id !== 1 || data.bound_offering.term_code !== 'DEMO-AUT26' || data.bound_offering.course_code !== 'DEMO-101' || data.bound_offering.section !== 'A' ||
      data.coverage_status !== 'not_proven_complete' || data.schedule_context !== 'integration_user_effective_not_student_specific' ||
      typeof data.retrieved_at !== 'string' || !/^\d{4}-\d{2}-\d{2}T.*(?:Z|[+-]\d{2}:\d{2})$/.test(data.retrieved_at) || !Number.isFinite(Date.parse(data.retrieved_at)) ||
      !Array.isArray(data.assignments) || !Array.isArray(data.quizzes) || data.assignments.length > 1000 || data.quizzes.length > 1000) fail()
  const modules = new Set()
  const parse = (rows, type) => {
    const ids = new Set()
    return rows.map(row => {
      if (!row || !id(row.source_id) || row.course_id !== '2' || !text(row.name) || ids.has(row.source_id)) fail()
      ids.add(row.source_id)
      const module = type === 'assignment' ? observed(row.course_module_id, id) : row.course_module_id
      if (type === 'quiz' && !id(module)) fail()
      const moduleId = typeof module === 'object' ? module.value : module
      if (moduleId != null) { if (modules.has(moduleId)) fail(); modules.add(moduleId) }
      const base = { source_id: row.source_id, course_id: '2', course_module_id: module, name: row.name }
      if (type === 'quiz') return { ...base,
        schedule: fields(row.schedule, { opens_at: date, closes_at: date, time_limit_seconds: integer }),
        attempt_limit: observed(row.attempt_limit, integer),
        grading: fields(row.grading, { method: v => integer(v) && v >= 1 && v <= 4, maximum_grade: number, raw_maximum_grade: number }) }
      const g = row.grading
      if (!g) fail()
      const configuration = observed(g.configuration, Number.isSafeInteger)
      const n = configuration.value
      const kind = n == null ? 'unknown' : n > 0 ? 'numeric' : n < 0 ? 'scale' : 'none'
      if (g.kind !== kind || g.maximum_score !== (kind === 'numeric' ? n : null) || g.scale_id !== (kind === 'scale' ? String(-n) : null)) fail()
      return { ...base, grading: { configuration, kind, maximum_score: g.maximum_score, scale_id: g.scale_id },
        dates: fields(row.dates, { opens_at: date, due_at: date, cutoff_at: date, marking_due_at: date }) }
    })
  }
  return { institution: { id: 1, code: 'EDUPULSE-DEMO' }, source: { id: 1, namespace: 'moodle-local-sandbox' },
    bound_offering: { id: 1, term_code: 'DEMO-AUT26', course_code: 'DEMO-101', section: 'A' },
    course_id: '2', metadata_only: true, persisted: false, import_status: 'not_enabled',
    retrieved_at: data.retrieved_at, assignments: parse(data.assignments, 'assignment'), quizzes: parse(data.quizzes, 'quiz') }
}
export async function fetchMoodleMetadata(client, institutionId, signal) {
  if (institutionId !== 1) fail()
  const { data } = await client.get(`/institutions/${institutionId}/integrations/moodle/metadata/`, { signal, suppressAuthRetry: true })
  return parseMoodleMetadata(data, institutionId)
}
