"""Current-state institution authorization for the fixed, metadata-only sandbox reader."""
from rest_framework.exceptions import NotFound

from api.models import CourseOffering
from .moodle_metadata import MoodleMetadataReader
from .moodle_scope import approved_scope, NAMESPACE


def metadata_scope(user, institution_id):
    snapshot = approved_scope(user, institution_id, enabled_variable='MOODLE_METADATA_ENABLED', source_id=1)
    if snapshot[0] != 1 or len(snapshot[2]) != 1 or snapshot[2][0][0] != '2' or snapshot[2][0][2] != 1:
        raise NotFound('Moodle metadata unavailable.')
    offering = CourseOffering.objects.select_related('academic_term').filter(pk=1).first()
    if offering is None or (offering.academic_term.code, offering.course_code, offering.section) != ('DEMO-AUT26', 'DEMO-101', 'A'):
        raise NotFound('Moodle metadata unavailable.')
    return snapshot


def institution_moodle_metadata(*, user, institution_id):
    before = metadata_scope(user, institution_id)
    result = MoodleMetadataReader().definitions()
    if metadata_scope(user, institution_id) != before:
        raise NotFound('Moodle metadata unavailable.')
    result['institution'] = {'id': institution_id, 'code': 'EDUPULSE-DEMO'}
    result['source'] = {'id': 1, 'namespace': NAMESPACE}
    result['bound_offering'] = {'id': 1, 'term_code': 'DEMO-AUT26', 'course_code': 'DEMO-101', 'section': 'A'}
    result['expected_credential_scope'] = {'service_id': 3, 'integration_user_id': 3, 'course_context_id': 16,
                                           'verification': 'requires_operator_verification'}
    return result
