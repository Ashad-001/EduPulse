const validText = value => typeof value === 'string' && value.length > 0 && value.length <= 255
const validId = value => typeof value === 'string' && /^[1-9]\d*$/.test(value)
const fail = () => { throw new Error('Moodle preview response is unavailable.') }

export function parseMoodlePreview(data, institutionId) {
  if (data?.institution?.id !== institutionId || data.institution.code !== 'EDUPULSE-DEMO' ||
      !validText(data.institution.name) || data.mapping_status !== 'not_checked' ||
      data.academic_import_status !== 'not_enabled' || data.course_scope_status !== 'approved' ||
      data.source?.source !== 'moodle-local-sandbox' || !validText(data.source.site_name) ||
      !validId(data.source.integration_user_source_id) ||
      !/^\d{4}-\d{2}-\d{2}T.*(?:Z|[+-]\d{2}:\d{2})$/.test(data.retrieved_at) ||
      !Number.isFinite(Date.parse(data.retrieved_at)) || !Array.isArray(data.courses) || data.courses.length > 100) fail()
  const seen = new Set()
  const courses = data.courses.map(course => {
    if (!validId(course.source_id) || seen.has(course.source_id) || !validText(course.title) ||
        !Number.isSafeInteger(course.bound_offering?.id) || course.bound_offering.id < 1 ||
        !['title', 'course_code', 'section', 'term_code', 'term_name'].every(key => validText(course.bound_offering[key])) ||
        !Array.isArray(course.enrolled_users)) fail()
    seen.add(course.source_id)
    const users = new Set()
    const accounts = course.enrolled_users.map(account => {
      if (!validId(account.source_id) || users.has(account.source_id) ||
          account.display_name !== null && !validText(account.display_name) ||
          !Array.isArray(account.roles) || !Array.isArray(account.classifications) ||
          !account.classifications.length ||
          !account.classifications.every(role => ['student', 'teacher', 'manager', 'administrator', 'unknown'].includes(role)) ||
          !['valid', 'unknown'].includes(account.role_data_status) ||
          account.is_service_account !== (account.source_id === data.source.integration_user_source_id) ||
          account.is_student !== (!account.is_service_account && account.role_data_status === 'valid' &&
            account.classifications.length === 1 && account.classifications[0] === 'student')) fail()
      users.add(account.source_id)
      const roles = account.roles.map(role => {
        if (!validId(role.source_role_id) || !validText(role.shortname) ||
            role.name !== null && !validText(role.name)) fail()
        return { source_role_id: role.source_role_id, shortname: role.shortname, name: role.name }
      })
      return { source_id: account.source_id, display_name: account.display_name, roles,
        classifications: account.classifications, is_service_account: account.is_service_account,
        is_student: account.is_student }
    })
    if (course.enrolled_account_count !== accounts.length ||
        course.student_account_count !== accounts.filter(a => a.is_student).length) fail()
    const breakdown = { students: 0, teachers: 0, managers: 0, unknown: 0, service: 0 }
    for (const account of accounts) {
      if (account.is_service_account) breakdown.service++
      else {
        if (account.is_student) breakdown.students++
        if (account.classifications.includes('teacher')) breakdown.teachers++
        if (account.classifications.some(role => ['manager', 'administrator'].includes(role))) breakdown.managers++
        if (account.classifications.includes('unknown')) breakdown.unknown++
      }
    }
    const offering = Object.fromEntries(['id', 'title', 'course_code', 'section', 'term_code', 'term_name']
      .map(key => [key, course.bound_offering[key]]))
    return { source_id: course.source_id, title: course.title, bound_offering: offering,
      accounts, breakdown }
  })
  return { siteName: data.source.site_name, release: validText(data.source.release) ? data.source.release : null,
    retrievedAt: new Date(data.retrieved_at).toISOString().replace(/\.\d{3}Z$/, 'Z'), courses }
}

export async function fetchMoodlePreview(client, institutionId, signal) {
  if (!Number.isSafeInteger(institutionId) || institutionId < 1) fail()
  const { data } = await client.get(`/institutions/${institutionId}/integrations/moodle/preview/`, { signal })
  return parseMoodlePreview(data, institutionId)
}
