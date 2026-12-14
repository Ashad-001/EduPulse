import { parsePage, rolePresentation } from './institutionData.js'

export const NO_ELIGIBLE_ACCOUNT = 'No eligible account found. Check the username and try again.'
const id = value => Number.isSafeInteger(value) && value > 0
const invalid = () => { throw new Error('Member data is unavailable: invalid API response.') }
const date = value => typeof value === 'string' && /^\d{4}-\d{2}-\d{2}T/.test(value) && Number.isFinite(Date.parse(value))

export function usernameError(value) {
  const name = typeof value === 'string' ? value.trim() : ''
  if (!name) return 'Enter an exact username.'
  // Django UnicodeUsernameValidator: Unicode letters/numbers, underscore and . @ + -.
  if ([...name].length > 150 || !/^[\p{L}\p{N}_.@+\-]+$/u.test(name)) return 'Use up to 150 letters, numbers or . @ + - _ characters.'
  return null
}

export function parseMembership(value) {
  if (!value || !id(value.id) || !id(value.user) || usernameError(value.username) || value.username !== value.username.trim() || !rolePresentation(value.institutional_role) || !['active', 'deactivated'].includes(value.status) || !(value.student_identifier === null || typeof value.student_identifier === 'string' && [...value.student_identifier].length <= 64) || !date(value.created_at) || !(value.deactivated_at === null || date(value.deactivated_at))) invalid()
  if ((value.status === 'active') !== (value.deactivated_at === null)) invalid()
  const { id: membershipId, user, username, institutional_role, status, student_identifier, created_at, deactivated_at } = value
  return { id: membershipId, user, username, institutional_role, status, student_identifier, created_at, deactivated_at }
}

export function parseMembershipPage(data, institutionId, options) {
  if (!id(institutionId)) invalid()
  return parsePage(data, `/institutions/${institutionId}/memberships/`, parseMembership, options)
}

export function membershipPayload(account, role, identifier = '') {
  if (!id(account?.user_id) || !['teacher', 'student'].includes(role)) throw new Error('Find an eligible account and choose Teacher or Student.')
  const payload = { user: account.user_id, institutional_role: role }
  if (role === 'student') {
    const normalized = identifier.trim().toUpperCase()
    if ([...normalized].length > 64) throw new Error('Student identifier must contain at most 64 characters.')
    payload.student_identifier = normalized || null
  }
  return payload
}

export function createMembershipService(client) {
  const root = institutionId => { if (!id(institutionId)) invalid(); return `/institutions/${institutionId}/memberships/` }
  return {
    async list(institutionId, page = 1, { signal } = {}) {
      if (!id(page)) invalid()
      const { data } = await client.get(root(institutionId), { params: { page, page_size: 20 }, signal })
      return parseMembershipPage(data, institutionId, { page, baseURL: client.defaults.baseURL })
    },
    async lookup(institutionId, username, { signal } = {}) {
      if (usernameError(username)) throw new Error(usernameError(username))
      const exact = username.trim()
      const { data } = await client.get(root(institutionId) + 'lookup/', { params: { username: exact }, signal })
      if (!data || !id(data.user_id) || data.username !== exact) invalid()
      return { user_id: data.user_id, username: data.username }
    },
    async create(institutionId, payload) {
      const { data } = await client.post(root(institutionId), payload)
      return parseMembership(data)
    },
    async deactivate(institutionId, membershipId) {
      if (!id(membershipId)) invalid()
      const { data } = await client.post(root(institutionId) + `${membershipId}/deactivate/`, {})
      return parseMembership(data)
    }
  }
}
