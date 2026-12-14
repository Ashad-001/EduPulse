import assert from 'node:assert/strict'
import test from 'node:test'
import { academicCheckpointTime, checkpointName } from './awardCheckpoint.mjs'

test('the active checkpoint and historical preview share the approved academic labels', () => {
  assert.deepEqual(['week_2', 'week_6', 'midterm', 'week_12', 'pre_final'].map(checkpointName),
    ['Week 2', 'Week 6', 'Midterm', 'Week 12', 'Pre-final'])
})
test('academic checkpoints use Bahrain local time across the UTC day boundary', () => {
  assert.equal(academicCheckpointTime('2026-11-01T23:00:00Z'), '2 Nov 2026 · 02:00 Bahrain')
  assert.equal(academicCheckpointTime('2026-11-02T02:00:00+03:00'), '2 Nov 2026 · 02:00 Bahrain')
  assert.equal(academicCheckpointTime(null), 'Academic time unavailable')
  assert.equal(academicCheckpointTime('2026-11-02'), 'Academic time unavailable')
})
