"""Resolve the fixed fictional Moodle crosswalk without writing academic evidence."""
from django.core.exceptions import ValidationError

from ..models import Enrollment, ExternalMembershipIdentity, ExternalOfferingIdentity


def resolve_demo_student(*, course_id, moodle_user_id):
    if type(course_id) is not int or course_id != 2 or type(moodle_user_id) is not int:
        raise ValidationError("Unexpected Moodle evidence scope.")
    pair = {5: (3, 1), 6: (4, 3)}.get(moodle_user_id)
    if pair is None:
        raise ValidationError("Unapproved Moodle student.")
    member_id, enrollment_id = pair
    source_scope = dict(record__source_id=1, record__source__institution_id=1,
                        record__source__institution__code="EDUPULSE-DEMO",
                        record__source__institution__status="active",
                        record__source__namespace="moodle-local-sandbox", record__source__status="active",
                        record__source__category="lms", record__source_context="")
    offerings = list(ExternalOfferingIdentity.objects.filter(
        **source_scope, record__entity_type="course_offering", record__external_id="2",
        target__academic_term__institution_id=1,
    ).values_list("target_id", flat=True)[:2])
    if offerings != [1]:
        raise ValidationError("Moodle course binding is missing or incorrect.")
    matches = list(ExternalMembershipIdentity.objects.filter(
        **source_scope, record__entity_type="membership", record__external_id=str(moodle_user_id),
    ).values_list("target_id", flat=True)[:2])
    if matches != [member_id]:
        raise ValidationError("Moodle student binding is missing or incorrect.")
    # Check aliases across every context for this source, including inactive targets.
    aliases = ExternalMembershipIdentity.objects.filter(record__source_id=1, target_id=member_id)
    external_aliases = ExternalMembershipIdentity.objects.filter(
        record__source_id=1, record__external_id=str(moodle_user_id))
    if aliases.count() != 1 or external_aliases.count() != 1:
        raise ValidationError("Moodle student binding is ambiguous.")
    if not Enrollment.objects.filter(
        pk=enrollment_id, course_offering_id=1, course_offering__academic_term__institution_id=1,
        membership_id=member_id, membership__institution_id=1, membership__institutional_role="student",
        membership__status="active", membership__user__is_active=True, status="active",
    ).exists():
        raise ValidationError("Active offering enrollment could not be established.")
    return member_id, enrollment_id
