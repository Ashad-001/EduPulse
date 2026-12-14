"""Validate the disposable Moodle authority envelope without ORM or network access."""
from dataclasses import dataclass, field
import json

from . import moodle_staging as staging

CONTRACT = 'moodle_course2_authority.v1'
ENVELOPE = {'contract', 'source_origin', 'course_id', 'context_id', 'observed_at', 'retrieved_at',
            'consistency', 'records'}
RESULT = {'state', 'grade_item_id', 'grade_row_id', 'grade_modified_at', 'override_at', 'locked', 'history',
          'history_truncated', 'provider_revision', 'supersedes', 'published_at', 'assessment_at'}
WITHHELD = {'activity_unavailable', 'activity_release_unverified', 'course_grades_withheld', 'grade_item_unverified',
            'pending_recalculation', 'grade_item_hidden', 'grade_excluded', 'individual_grade_hidden'}
COVERAGE = {'current_records', 'current_count', 'current_as_of', 'historical_interval', 'non_submission', 'limits'}
LIMITS = {'unsupported_effective_assignment_scope', 'submission_limit', 'historical_coverage_unverified', 'submission_locked'}
AUDIT_SOURCES = {'mod/assign', 'mod/quiz', 'manual', 'system', 'import'}


@dataclass(frozen=True)
class Observation:
    key: tuple
    digest: str
    observed_at: int
    effective_score: int | float | None
    published_at: None
    non_submission: str
    facts_json: str = field(repr=False)
    ready_for_approval: bool = False


@dataclass(frozen=True)
class Snapshot:
    scope: tuple
    observed_at: int
    retrieved_at: int
    records: tuple[Observation, ...]


def _exact(obj, fields, reason):
    staging.require(type(obj) is dict and obj.keys() == fields, reason)


def _result(result, row, observed, history_ids):
    _exact(result, RESULT, 'result_shape')
    state = result['state']
    staging.require(isinstance(state, str) and (state in WITHHELD or state in {'published', 'ungraded'}), 'result_state')
    staging.require(all(result[key] is None for key in ('published_at', 'provider_revision', 'supersedes', 'assessment_at')),
                    'unsupported_result_authority')
    normalized = 'unknown' if state in WITHHELD else state
    staging.require(row['result_state'] == normalized and row['graded_at'] is None, 'result_state_conflict')
    history = result['history']
    staging.require(type(history) is list and len(history) <= 20 and type(result['history_truncated']) is bool
                    and (not result['history_truncated'] or len(history) == 20), 'history_bounds')
    for key in ('grade_modified_at', 'override_at'):
        value = result[key]
        staging.require(value is None or (staging.epoch(value) and value <= observed), 'result_time')
    if state == 'published':
        staging.require(staging.epoch(result['grade_item_id']) and staging.epoch(result['grade_row_id'])
                        and type(result['locked']) is bool and (result['override_at'] is None or row['overridden']),
                        'grade_identity')
    else:
        staging.require(not history and not result['history_truncated'] and all(result[key] is None for key in (
            'grade_item_id', 'grade_row_id', 'locked', 'grade_modified_at', 'override_at')), 'withheld_grade_details')
    for event in history:
        _exact(event, {'id', 'action', 'source', 'recorded_at'}, 'audit_shape')
        stamp, source, identifier = event['recorded_at'], event['source'], event['id']
        staging.require(staging.epoch(identifier) and identifier not in history_ids and type(event['action']) is int
            and event['action'] in (1, 2, 3) and (source is None or isinstance(source, str) and source in AUDIT_SOURCES)
            and (stamp is None or staging.epoch(stamp) and stamp <= observed), 'audit_evidence')
        history_ids.add(identifier)


def _coverage(coverage, row, observed, event):
    _exact(coverage, COVERAGE, 'coverage_shape')
    state, count, as_of, limits = (coverage[key] for key in ('current_records', 'current_count', 'current_as_of', 'limits'))
    staging.require(state in ('unknown', 'complete', 'incomplete') and coverage['historical_interval'] is None
        and coverage['non_submission'] == 'unknown' and type(limits) is list and len(limits) <= len(LIMITS)
        and all(isinstance(limit, str) and limit in LIMITS for limit in limits)
        and len(limits) == len(set(limits)), 'unsupported_coverage')
    if state == 'complete':
        staging.require(row['activity_type'] == 'assign' and type(count) is int and 0 <= count <= 20
            and type(as_of) is int and as_of == observed and 'historical_coverage_unverified' in limits
            and (count > 0) == (row['submission_id'] is not None), 'coverage_boundary')
    else:
        staging.require(count is None and as_of is None and row['submission_id'] is None, 'coverage_boundary')
    staging.require((event is None) == (row['submitted_at'] is None)
        and (event is None or staging.epoch(event)), 'submission_event')


def validate(payload, *, scope, retrieved_at):
    """The caller supplies independently bound scope and receipt time. No legacy fallback."""
    staging.require(type(scope) is tuple and scope == staging.SCOPE and all(type(i) is int for i in scope[1:]), 'scope')
    _exact(payload, ENVELOPE, 'authority_envelope')
    staging.require(payload['contract'] == CONTRACT and payload['source_origin'] == 'http://127.0.0.1:8192'
        and type(payload['course_id']) is int and payload['course_id'] == 2 and type(payload['context_id']) is int
        and payload['context_id'] == 16 and payload['retrieved_at'] is None, 'authority_version_or_scope')
    observed = payload['observed_at']
    staging.require(staging.epoch(observed) and staging.epoch(retrieved_at) and observed <= retrieved_at, 'observation_time')
    marker = payload['consistency']
    _exact(marker, {'state', 'engine', 'isolation', 'read_only'}, 'consistency_shape')
    staging.require(marker['state'] == 'consistent' and marker['engine'] == 'InnoDB'
        and marker['isolation'] == 'REPEATABLE READ' and marker['read_only'] is True, 'source_not_consistent')
    rows = payload['records']
    staging.require(type(rows) is list and len(rows) == 8, 'incomplete_scope')
    keys, attempts, submissions, events, grades, history_ids = (set() for _ in range(6))
    grade_items = {}
    output = []
    for entry in rows:
        _exact(entry, {'record', 'coverage', 'result', 'submission_event_id'}, 'authority_row')
        row, result, event = entry['record'], entry['result'], entry['submission_event_id']
        key = staging._record(row, observed, attempts)
        _result(result, row, observed, history_ids)
        _coverage(entry['coverage'], row, observed, event)
        for identifier, seen in ((key, keys), (row['submission_id'], submissions),
                                 (event, events), (result['grade_row_id'], grades)):
            if identifier is not None:
                staging.require(identifier not in seen, 'duplicate_identity')
                seen.add(identifier)
        grade_item = result['grade_item_id']
        if grade_item is not None:
            module = key[0]
            staging.require(grade_items.setdefault(module, grade_item) == grade_item, 'grade_item_conflict')
        # Point-in-time scan timestamps change on fresh observations without defining a new provider revision.
        semantic = {**entry, 'coverage': {**entry['coverage'], 'current_as_of': None}}
        output.append(Observation((scope, *key), staging.digest(semantic), observed, row['effective_score'],
                                  None, 'unknown', json.dumps(entry, allow_nan=False, sort_keys=True)))
    staging.require(len(set(grade_items.values())) == len(grade_items), 'grade_item_conflict')
    return Snapshot(scope, observed, retrieved_at, tuple(output))


def reconcile(previous, current):
    staging.require(previous.key == current.key, 'reconciliation_scope_mismatch')
    return 'replay' if previous.digest == current.digest else 'needs_reconciliation'
