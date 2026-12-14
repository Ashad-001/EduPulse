import test from 'node:test'
import assert from 'node:assert/strict'
import { accountLabel, csvTemplate, errorMessage, matchesPerson, navigation } from './awardAdmin.mjs'

test('only eligible roles and actual password readiness are reflected in the directory', () => {
  const member = {name: 'Ren Example', identifier: 'FICTION-01', active: true, role: 'teacher', sign_in_ready: false}
  assert.equal(accountLabel(member), 'Sign-in not set up')
  assert.equal(accountLabel({...member, active: false}), 'Inactive')
  assert.equal(matchesPerson(member, ' fiction-01 ', 'teacher'), true)
  assert.equal(matchesPerson(member, 'Ren', 'student'), false)
})

test('CSV template and validation messages do not imply invitations or credentials', () => {
  assert.equal(csvTemplate.split('\n')[0], 'institutional_identifier,first_name,last_name,role')
  assert.equal(errorMessage({response:{data:{field:['A useful validation error.']}}}), 'A useful validation error.')
  assert.equal(new Set(navigation.map(item => item.path)).size, 6)
})
