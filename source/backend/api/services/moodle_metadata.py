"""Optional service-3 definition reader. No ORM, site-info, student data or writes."""
import math
import os
import json
from datetime import datetime, timezone

from .moodle import MoodleTransport, MoodleUnavailable, identifier, label

METADATA_FUNCTIONS = ('mod_assign_get_assignments', 'mod_quiz_get_quizzes_by_courses')
COURSE_ID = '2'
BASE_URL = 'http://127.0.0.1:8096'
MAX_ACTIVITIES = 1000


def invalid():
    raise MoodleUnavailable('Moodle metadata is incomplete or invalid.')


def integer(value, minimum=0, maximum=2 ** 63 - 1):
    if type(value) is not int or value < minimum or (maximum is not None and value > maximum):
        invalid()
    return value


def number(value):
    try:
        valid = type(value) in (int, float) and value >= 0 and math.isfinite(value)
    except OverflowError:
        valid = False
    if not valid:
        invalid()
    return value


def observation(row, key, validate):
    """Do not conflate omitted fields, explicit nulls and actual zero values."""
    if key not in row:
        return {'state': 'absent'}
    if row[key] is None:
        return {'state': 'null', 'value': None}
    return {'state': 'value', 'value': validate(row[key])}


def flag(value):
    return integer(value, maximum=1)


def plain_label(value):
    value = label(value)
    if '<' in value or '>' in value:
        invalid()
    return value


def reopen_method(value):
    if not isinstance(value, str) or value not in {'none', 'manual', 'untilpass'}:
        invalid()
    return value


def course(value, expected_course=COURSE_ID):
    if identifier(value) != expected_course:
        invalid()
    return expected_course


def envelope(data, key):
    if (not isinstance(data, dict) or key not in data or 'warnings' not in data
            or not isinstance(data[key], list) or type(data['warnings']) is not list
            or data['warnings'] or len(data[key]) > MAX_ACTIVITIES):
        invalid()
    return data[key]


def assignment(row, expected_course=COURSE_ID):
    if not isinstance(row, dict):
        invalid()
    grade = observation(row, 'grade', lambda value: integer(value, minimum=-(2 ** 63)))
    configured = grade.get('value')
    kind = 'unknown' if configured is None else 'numeric' if configured > 0 else 'scale' if configured < 0 else 'none'
    return {
        'source_id': identifier(row.get('id')),
        'course_id': course(row.get('course'), expected_course),
        'course_module_id': observation(row, 'cmid', identifier),
        'name': plain_label(row.get('name')),
        'grading': {
            'configuration': grade, 'kind': kind,
            'maximum_score': configured if kind == 'numeric' else None,
            'scale_id': str(-configured) if kind == 'scale' else None,
            'marking_workflow': observation(row, 'markingworkflow', flag),
        },
        'dates': {target: observation(row, source, integer) for target, source in (
            ('due_at', 'duedate'), ('opens_at', 'allowsubmissionsfromdate'),
            ('cutoff_at', 'cutoffdate'), ('marking_due_at', 'gradingduedate'))},
        'submission': {target: observation(row, source, validate) for target, source, validate in (
            ('no_submissions', 'nosubmissions', flag), ('drafts', 'submissiondrafts', flag),
            ('team_submission', 'teamsubmission', flag),
            ('all_team_members_required', 'requireallteammemberssubmit', flag),
            ('reopen_method', 'attemptreopenmethod', reopen_method),
            ('max_attempts', 'maxattempts', lambda value: integer(value, minimum=-1)))},
        'source_updated_at': observation(row, 'timemodified', integer),
    }


def quiz(row, expected_course=COURSE_ID):
    if not isinstance(row, dict):
        invalid()
    return {
        'source_id': identifier(row.get('id')),
        'course_id': course(row.get('course'), expected_course),
        'course_module_id': identifier(row.get('coursemodule')),
        'name': plain_label(row.get('name')),
        'schedule': {target: observation(row, source, integer) for target, source in (
            ('opens_at', 'timeopen'), ('closes_at', 'timeclose'), ('time_limit_seconds', 'timelimit'))},
        'attempt_limit': observation(row, 'attempts', integer),
        'grading': {
            'method': observation(row, 'grademethod', lambda value: integer(value, minimum=1, maximum=4)),
            'maximum_grade': observation(row, 'grade', number),
            'raw_maximum_grade': observation(row, 'sumgrades', number),
        },
        'source_updated_at': observation(row, 'timemodified', integer),
    }


def unique_activities(rows, seen_modules):
    ids = set()
    for row in rows:
        module = row['course_module_id']
        module = module.get('value') if isinstance(module, dict) else module
        if row['source_id'] in ids or (module is not None and module in seen_modules):
            invalid()
        ids.add(row['source_id'])
        if module is not None:
            seen_modules.add(module)


class MoodleMetadataReader(MoodleTransport):
    """Only fixed assignment/quiz definition operations; credential scope is provisioned externally."""

    def __init__(self):
        if os.environ.get('MOODLE_METADATA_ENABLED') != 'true':
            raise MoodleUnavailable('Moodle metadata is disabled.')
        token = os.environ.get('MOODLE_METADATA_TOKEN', '')
        if token and token == os.environ.get('MOODLE_TOKEN'):
            raise MoodleUnavailable('A separate metadata credential is required.')
        super().__init__(base_url=BASE_URL, token=token, functions=METADATA_FUNCTIONS)

    def definitions(self):
        data = self._call(METADATA_FUNCTIONS[0], **{
            'courseids[0]': 2, 'capabilities[0]': 'mod/assign:view', 'includenotenrolledcourses': 0})
        courses = envelope(data, 'courses')
        if len(courses) > 1:
            invalid()
        assignments = []
        for row in courses:
            if not isinstance(row, dict):
                invalid()
            course(row.get('id'))
            if not isinstance(row.get('assignments'), list) or len(row['assignments']) > MAX_ACTIVITIES:
                invalid()
            assignments = [assignment(item) for item in row['assignments']]
        modules = set()
        unique_activities(assignments, modules)
        data = self._call(METADATA_FUNCTIONS[1], **{'courseids[0]': 2})
        quizzes = [quiz(row) for row in envelope(data, 'quizzes')]
        unique_activities(quizzes, modules)
        result = {
            'provider': 'moodle', 'metadata_only': True, 'course_id': COURSE_ID,
            'assignments': assignments, 'quizzes': quizzes,
            'retrieved_at': datetime.now(timezone.utc).isoformat(),
            'persisted': False, 'import_status': 'not_enabled',
            'coverage_status': 'not_proven_complete',
            'coverage_note': 'Missing or inaccessible metadata does not establish that an assessment does not exist.',
            'schedule_context': 'integration_user_effective_not_student_specific',
        }
        serialized = json.dumps(result, allow_nan=False)
        for secret in (self.token, os.environ.get('MOODLE_TOKEN', '')):
            if secret and secret in serialized:
                invalid()
        return result
