"""Validation of the exact integrated Moodle REST v1 byte envelopes."""
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
import json
import re

from django.core.exceptions import ValidationError

from .mapping_batch import canonical, digest

MANIFEST = '80a015722234eac3953503b543ef1adb0ac30bba2cfea5f16a630a0735ad35be'
ACTIVITIES = {2: {1: ('quiz', 1), 2: ('assign', 1)}, 3: {3: ('quiz', 2), 4: ('assign', 2)},
              4: {5: ('quiz', 3), 6: ('assign', 3)}}
FIELDS = {'contract', 'course_id', 'context_id', 'manifest_digest', 'observed_at', 'consistent_course_snapshot',
          'cross_course_snapshot', 'items', 'next_cursor'}
ROSTER = {'user_id', 'enrolment_id', 'role', 'state', 'starts_at', 'ends_at'}
RESULT = {'user_id', 'module_id', 'activity_id', 'activity_type', 'name', 'attempt_or_submission_id', 'activity_state',
          'event_at', 'grade_item_id', 'grade_row_id', 'maximum', 'score', 'result_state', 'grade_modified_at',
          'publication_at', 'provider_revision', 'historical_coverage'}
MAX_AGE = timedelta(hours=1)


@dataclass(frozen=True)
class RawPage:
    body: bytes
    retrieved_at: datetime


@dataclass(frozen=True)
class SubmissionEvent:
    event_id: int
    module_id: int
    user_id: int
    submission_id: int
    occurred_at: int


@dataclass(frozen=True)
class NativeAssignmentGrade:
    grade_id: int
    module_id: int
    user_id: int
    submission_id: int
    grader_id: int
    modified_at: int


@dataclass(frozen=True)
class CourseCapture:
    roster: RawPage
    authority: RawPage
    submission_events: tuple[SubmissionEvent, ...] = ()
    native_assignment_grades: tuple[NativeAssignmentGrade, ...] = ()


def require(condition, message):
    if not condition:
        raise ValidationError(message)


def positive(value):
    return type(value) is int and 0 < value <= 2**63 - 1


def _unique(pairs):
    obj = dict(pairs)
    require(len(obj) == len(pairs), 'Duplicate JSON key in Moodle response.')
    return obj


def _nonfinite(_):
    raise ValidationError('Nonfinite JSON number.')


def _page(page, kind, course, context, now):
    require(type(page) is RawPage and type(page.body) is bytes and 0 < len(page.body) <= 256 * 1024 and
            isinstance(page.retrieved_at, datetime) and page.retrieved_at.utcoffset() is not None,
            'Bounded original REST bytes and an aware retrieval time are required.')
    body_hash = digest(page.body)
    try:
        obj = json.loads(page.body.decode('utf-8'), object_pairs_hook=_unique, parse_float=Decimal, parse_constant=_nonfinite)
    except (ValueError, UnicodeError, RecursionError):
        raise ValidationError('Invalid Moodle JSON body.') from None
    require(type(obj) is dict and set(obj) == FIELDS and
            obj['contract'] == f'moodle_integrated_demo_{kind}.v1' and
            type(obj['course_id']) is int and obj['course_id'] == course and
            type(obj['context_id']) is int and obj['context_id'] == context and obj['manifest_digest'] == MANIFEST and
            obj['consistent_course_snapshot'] is True and obj['cross_course_snapshot'] is False and type(obj['items']) is list,
            'Moodle contract, manifest or course scope differs.')
    cursor = obj.pop('next_cursor')
    require((type(cursor) is str and re.fullmatch(rf'{course - 1}\.[0-9]{{1,10}}\.[0-9a-f]{{64}}', cursor)) if course < 4 else cursor is None,
            'Invalid continuation boundary.')
    observed = obj['observed_at']
    require(positive(observed) and observed <= int(now.timestamp()), 'Invalid Moodle observation time.')
    observed_at = datetime.fromtimestamp(observed, UTC)
    retrieved = page.retrieved_at.astimezone(UTC)
    require(now - MAX_AGE <= observed_at <= retrieved <= now and retrieved - observed_at < timedelta(minutes=2),
            'Snapshot is stale or retrieval chronology is invalid.')
    return obj, body_hash, observed_at, retrieved


def _number(value):
    require(type(value) in (int, Decimal), 'Exact numeric score required.')
    decimal = Decimal(value)
    require(decimal.is_finite() and 0 <= decimal <= 10 and (not decimal or decimal == decimal.quantize(Decimal('0.00000001'))),
            'Unsupported Moodle score precision or range.')
    return '0' if decimal == 0 else format(decimal.normalize(), 'f')


def _event(value, observed):
    return value is None or (positive(value) and value <= observed)


def _result(row, activities, members, observed):
    require(type(row) is dict and set(row) == RESULT and positive(row['user_id']) and row['user_id'] in members and
            positive(row['module_id']) and row['module_id'] in activities and positive(row['activity_id']) and
            (row['activity_type'], row['activity_id']) == activities[row['module_id']], 'Unexpected Moodle result reference.')
    require(type(row['name']) is str and 0 < len(row['name']) <= 200 and row['name'].strip() == row['name'] and
            row['historical_coverage'] == 'unknown' and row['publication_at'] is None and row['provider_revision'] is None and
            positive(row['grade_item_id']) and _number(row['maximum']) == '10', 'Unsupported Moodle result authority.')
    source_id = row['attempt_or_submission_id']
    state, activity = row['result_state'], row['activity_state']
    isquiz = row['activity_type'] == 'quiz'
    done = activity == ('finished' if isquiz else 'submitted')
    require(activity in (('unknown', 'inprogress', 'overdue', 'finished', 'abandoned') if isquiz else
                         ('unknown', 'new', 'draft', 'submitted', 'reopened')) and
            ((activity == 'unknown' and source_id is None) or (activity != 'unknown' and positive(source_id))) and
            (_event(row['event_at'], observed) and positive(row['event_at']) if isquiz and done else row['event_at'] is None),
            'Invalid activity identity or event time.')
    score = row['score']
    if state == 'released':
        require(done and positive(row['grade_row_id']) and positive(row['grade_modified_at']) and
                _event(row['grade_modified_at'], observed) and (not isquiz or row['grade_modified_at'] >= row['event_at']),
                'Released result lacks matching grade provenance.')
        score = _number(score)
    else:
        require(state in ('ungraded', 'withheld', 'missing') and score is None and row['grade_row_id'] is None and
                row['grade_modified_at'] is None and (state == 'withheld' or (state == 'ungraded') == done),
                'Non-released result has conflicting state or a score.')
    return dict(row, maximum='10', score=score)


def prepare_captures(captures, relationships, now):
    """Hash original bodies before parsing; return cursor-free validated data."""
    require(type(captures) is tuple and len(captures) == 3, 'Exactly three independent course packages required.')
    result = []
    source_ids, grade_rows, grade_items, events, assignment_grades = set(), set(), {}, set(), set()
    for course, capture in zip(ACTIVITIES, captures, strict=True):
        require(type(capture) is CourseCapture, 'Invalid course package.')
        binding = next(row for row in relationships if row['type'] == 'offering' and row['external'] == course)
        members = {row['member']: row['external'] for row in relationships if row['type'] == 'enrolment' and row['course'] == course}
        roster, rhash, robs, rret = _page(capture.roster, 'roster', course, binding['context'], now)
        authority, ahash, aobs, aret = _page(capture.authority, 'authority', course, binding['context'], now)
        require(robs <= aobs and rret <= aret and aret - rret < timedelta(minutes=2) and len(roster['items']) == 2 and
                len(authority['items']) == 4, 'Incomplete course package or inconsistent page chronology.')
        seen = set()
        for row in roster['items']:
            require(type(row) is dict and set(row) == ROSTER and positive(row['user_id']) and row['user_id'] in members and
                    row['user_id'] not in seen and positive(row['enrolment_id']) and row['enrolment_id'] == members[row['user_id']] and
                    row['role'] == 'student' and row['state'] == 'active' and _event(row['starts_at'], roster['observed_at']) and
                    (row['ends_at'] is None or (positive(row['ends_at']) and row['ends_at'] > authority['observed_at'])),
                    'Ineligible or conflicting roster relationship.')
            seen.add(row['user_id'])
        facts = [_result(row, ACTIVITIES[course], members, authority['observed_at']) for row in authority['items']]
        pairs = {(row['user_id'], row['module_id']): row for row in facts}
        require(set(pairs) == {(user, module) for user in members for module in ACTIVITIES[course]}, 'Incomplete result matrix.')
        for row in facts:
            source_id, grade_row = row['attempt_or_submission_id'], row['grade_row_id']
            ref = (row['activity_type'], source_id)
            require(source_id is None or ref not in source_ids, 'Duplicated Moodle activity evidence.')
            require(grade_row is None or grade_row not in grade_rows, 'Duplicated effective grade row.')
            require(grade_items.setdefault(row['grade_item_id'], row['module_id']) == row['module_id'], 'Mixed grade item authority.')
            if source_id is not None:
                source_ids.add(ref)
            if grade_row is not None:
                grade_rows.add(grade_row)
        require(len({(row['module_id'], row['grade_item_id']) for row in facts}) == 2, 'Mixed grade items within an activity.')
        require(type(capture.submission_events) is tuple and len(capture.submission_events) <= 2, 'Invalid submission provenance.')
        event_pairs = set()
        for event in capture.submission_events:
            require(type(event) is SubmissionEvent and all(positive(value) for value in vars(event).values()), 'Invalid native event.')
            pair = (event.user_id, event.module_id)
            row = pairs.get(pair)
            require(row is not None and row['activity_type'] == 'assign' and row['activity_state'] == 'submitted' and
                    row['attempt_or_submission_id'] == event.submission_id and event.event_id not in events and
                    pair not in event_pairs and _event(event.occurred_at, authority['observed_at']) and
                    (row['grade_modified_at'] is None or event.occurred_at <= row['grade_modified_at']),
                    'Native submission event disagrees with Moodle snapshot.')
            events.add(event.event_id)
            event_pairs.add(pair)
            row['verified_submission'] = vars(event).copy()
        require(type(capture.native_assignment_grades) is tuple and len(capture.native_assignment_grades) <= 2,
                'Invalid native assignment grading provenance.')
        grader = next(row['member'] for row in relationships if row['type'] == 'teacher_role' and row['course'] == course)
        grade_pairs = set()
        for grade in capture.native_assignment_grades:
            require(type(grade) is NativeAssignmentGrade and all(positive(value) for value in vars(grade).values()),
                    'Invalid native assignment grade reference.')
            pair = (grade.user_id, grade.module_id)
            row = pairs.get(pair)
            require(row is not None and row['activity_type'] == 'assign' and row['result_state'] == 'released' and
                    row['attempt_or_submission_id'] == grade.submission_id and grade.grader_id == grader and grade.grade_id not in assignment_grades and
                    pair not in grade_pairs and grade.modified_at <= row['grade_modified_at'] and
                    ('verified_submission' not in row or row['verified_submission']['occurred_at'] <= grade.modified_at),
                    'Native grade disagrees with Moodle result authority.')
            assignment_grades.add(grade.grade_id)
            grade_pairs.add(pair)
            row['verified_assignment_grade'] = vars(grade).copy()
        authority['items'] = facts
        result.append((roster, authority, rhash, ahash, robs, rret, aobs, aret))
    return result


def page_fingerprint(page):
    roster, authority, rhash, ahash, _, rret, _, aret = page
    return digest(canonical([roster, authority, rhash, ahash, rret.isoformat(), aret.isoformat()]))
