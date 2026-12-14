import assert from 'node:assert/strict'
import test from 'node:test'
import { scheduleDateOffset, scheduleSegments } from './awardScheduleLayout.mjs'

const lesson = (id, start, end, status = 'scheduled') => ({
  id, starts_at: start + ':00+03:00', ends_at: end + ':00+03:00', status,
})
const sun = '2026-12-06'
const mon = scheduleDateOffset(sun, 1)

test('local midnight splits a session into chronological grid and agenda segments', () => {
  const rows = [lesson('night', sun + 'T23:22', mon + 'T01:22'), lesson('morning', mon + 'T04:22', mon + 'T05:22')]
  assert.deepEqual(scheduleSegments(rows, [sun, mon]).map(({ date, from, to }) => [date, from, to]),
    [[sun, 1402, 1440], [mon, 0, 82], [mon, 262, 322]])
  assert.deepEqual(scheduleSegments(rows, [mon]).map(({ row }) => row.id), ['night', 'morning'])
  assert.equal(scheduleSegments([lesson('midnight', sun + 'T23:00', mon + 'T00:00')], [mon]).length, 0)
})

test('overlapping grid cards get separate lanes and retain cancellation and rescheduling evidence', () => {
  const rows = [lesson('last', sun + 'T11:00', sun + 'T12:00', 'rescheduled'),
    lesson('overlap', sun + 'T09:30', sun + 'T10:00', 'cancelled'),
    lesson('first', sun + 'T09:00', sun + 'T10:30')]
  assert.deepEqual(scheduleSegments(rows, [sun]).map(({ row, lane, laneCount }) => [row.id, row.status, lane, laneCount]),
    [['first', 'scheduled', 0, 2], ['overlap', 'cancelled', 1, 2], ['last', 'rescheduled', 0, 1]])
})
