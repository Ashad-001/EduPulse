"""Internal non-authoritative draft authoring. No API, import or publication action."""
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone
from ..assessment_metadata import content_hash, metadata, snapshot
from ..models import AssessmentDefinition, AssessmentDefinitionRevision, AuditEvent
from .academics import _authorize, _offering
from .academic_authority import authorize_assessment_write, assessment_actor_scope, require_assessment_capability


def _audit(actor,scope,definition,revision,action):
    AuditEvent.objects.create(institution=scope,actor=actor,action=action,object_type="assessment_definition",object_id=str(definition.pk),
        metadata={"course_offering_id":definition.course_offering_id,"assessment_revision_id":revision.pk})


def _definition(scope,definition,*,writable=False):
    if not isinstance(definition,AssessmentDefinition): raise ValidationError("Existing draft definition required.")
    current=AssessmentDefinition.objects.select_for_update().filter(pk=definition.pk,institution=scope,stage="draft").first()
    if current is None: raise ValidationError("Definition is unavailable in this institution.")
    _offering(scope,current.course_offering,writable=writable)
    return current


@transaction.atomic
def create_definition(*,actor,institution,course_offering,metadata):
    actor,scope,offering=authorize_assessment_write(actor=actor,institution=institution,course_offering=course_offering,operation="definition.create")
    return record_definition(actor, scope, offering, metadata)


def record_definition(actor, scope, offering, metadata):
    """Persist a definition after the calling service establishes its authority."""
    from ..assessment_metadata import metadata as normalize
    values=normalize(metadata)
    definition=AssessmentDefinition.objects.create(institution=scope,course_offering=offering)
    revision=AssessmentDefinitionRevision.objects.create(definition=definition,sequence=1,author=actor,**values)
    AssessmentDefinition.objects.filter(pk=definition.pk).update(current_revision=revision,updated_at=timezone.now())
    _audit(actor,scope,definition,revision,"assessment_definition.created")
    definition.refresh_from_db()
    return definition


@transaction.atomic
def append_revision(*,actor,institution,definition,expected_revision_id,changes):
    actor,scope,membership=assessment_actor_scope(actor,institution)
    definition=_definition(scope,definition,writable=True)
    require_assessment_capability(scope,membership,definition.course_offering,"definition.revise")
    previous=definition.current_revision
    if previous is None or type(expected_revision_id) is not int or previous.pk!=expected_revision_id: raise ValidationError("Current revision changed; reread before revising.")
    values=metadata(changes,base=snapshot(previous))
    if content_hash(values)==previous.content_hash: return previous
    revision=AssessmentDefinitionRevision.objects.create(definition=definition,sequence=previous.sequence+1,previous=previous,author=actor,**values)
    changed=AssessmentDefinition.objects.filter(pk=definition.pk,current_revision_id=expected_revision_id).update(current_revision=revision,updated_at=timezone.now())
    if changed!=1: raise ValidationError("Current revision changed; reconcile the draft.")
    _audit(actor,scope,definition,revision,"assessment_definition.revised")
    return revision


@transaction.atomic
def read_current(*,actor,institution,definition):
    _,scope=_authorize(actor,institution)
    return _definition(scope,definition).current_revision
