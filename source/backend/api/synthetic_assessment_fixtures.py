"""Fictional offline-only catalog. No real institutions, students, courses or grades.

Creates fresh Python dictionaries only; no Django fixture loading or persistence.
"""
from .offline_assessment.contracts import ValidationContext,compute_hash,reference_key

# Independently calculated with a literal semantic dictionary + stdlib JSON/SHA256,
# without importing these builders or the validator implementation.
HASH_VECTORS={"definition":"032fd7a9b6cfdc70cbcb18f075a633b1a63ae1f5b719916b7340915268fc9804","attempt":"bcde40cf137eb08aa8290e2b0c53b14157d76ebed12b2239a22bd117d7219d8c","result":"f052b4c650c7429b6ae8f78797d804569e6be26011dce9ed669085dc264b7562"}


def context():
    return ValidationContext("SYNTHETIC-INSTITUTION-001","SYNTHETIC-INSTITUTION-001","synthetic-lms","SYNTHETIC-PRINCIPAL-001","synthetic-profile-v1",("synthetic-correction",))


def ref(kind): return {"context":"SYNTHETIC-CONTEXT","id":"SYNTHETIC-"+kind+"-001"}
def identity(kind): return {"kind":"external","ref":ref(kind)}
def definition_ref(): return {"definition_ref":ref("ASSESSMENT"),"revision":{"kind":"source_revision","value":"opaque-definition-A"}}
def attempt_ref(): return {"attempt_identity":identity("ATTEMPT"),"revision":{"kind":"source_revision","value":"opaque-attempt-A"}}


def seal(payload):
    payload["content_hash"]=compute_hash(payload,context())
    return payload


def base(category):
    result={"contract":"assessment_"+category+".v1","profile_version":"synthetic-profile-v1","receipt_key":"SYNTHETIC-RECEIPT-"+category.upper()+"-001","source_identifier":"synthetic-lms","identity":identity("ASSESSMENT" if category=="definition" else category.upper()),"source_revision":"opaque-A","source_times":{"created_at":None,"updated_at":None,"effective_at":None,"observed_at":None},"change":{"kind":"observation","supersedes_revision":None,"retract_fields":[]},"offering_ref":ref("OFFERING"),"content_hash":"0"*64}
    if category!="definition": result.update(student_ref=ref("STUDENT"),assessment_ref=ref("ASSESSMENT"),applicable_definition_revision=definition_ref())
    return result


def definition(**facts):
    body=base("definition")
    body["facts"]={"title":"SYNTHETIC assessment","category":"unknown","source_category":None,"score_kind":"unknown","maximum_score":None,"weight":None,"deadline":{"precision":"unknown","date":None,"instant":None,"timezone":None},"availability":"unknown","publication":"unknown"}
    body["facts"].update(facts)
    return seal(body)


def attempt(**facts):
    body=base("attempt")
    body["facts"]={"attempt_sequence":None,"submission_state":"unknown","submitted_at":None,"participation_state":"unknown","due_context":{"kind":"unknown"},"late_state":"unknown"}
    body["facts"].update(facts)
    return seal(body)


def result(**facts):
    body=base("result");body.update(result_kind="aggregate",attempt_revision_ref=None)
    body["facts"]={"result_state":"unknown","score_kind":"unknown","raw_score":None,"raw_label":None,"maximum_score":None,"graded_at":None,"authority_state":"unknown","publication":"unknown","correction_reason":None}
    body["facts"].update(facts)
    return seal(body)


def snapshot(observation):
    from .offline_assessment.reconciliation import MappingEvidence,Scenario,required_references
    body=observation.payload;scope=observation.context;refs=required_references(body)
    target_ids={"offering":"SYNTHETIC-OFFERING-LOCAL","student":"SYNTHETIC-MEMBER-LOCAL","definition":"SYNTHETIC-DEFINITION-LOCAL","definition_revision":"SYNTHETIC-DEFREV-LOCAL","attempt":"SYNTHETIC-ATTEMPT-LOCAL","attempt_revision":"SYNTHETIC-ATTEMPTREV-LOCAL","target":"SYNTHETIC-TARGET-LOCAL"}
    mappings=[]
    for role,value in refs.items():
        student_scoped=body["contract"]!="assessment_definition.v1"
        pinned=role in ("attempt","attempt_revision") or (role=="target" and body["contract"]=="assessment_attempt.v1")
        mappings.append(MappingEvidence(
            role=role,reference=reference_key(value),target=target_ids[role],
            institution=scope.institution,source_identifier=scope.source_identifier,approved=True,
            offering=None if role in ("offering","student") else target_ids["offering"],
            student=target_ids["student"] if student_scoped and role in ("target","attempt","attempt_revision") else None,
            definition=target_ids["definition"] if student_scoped and role in ("target","definition_revision","attempt","attempt_revision") else None,
            definition_revision=target_ids["definition_revision"] if pinned else None,
            attempt=target_ids["attempt"] if role=="attempt_revision" else None,
        ))
    resource={"assessment_definition.v1":"assessment_definitions","assessment_attempt.v1":"assessment_attempts","assessment_result.v1":"assessment_results"}[body["contract"]]
    return Scenario(scope.institution,scope.source_identifier,resource,tuple(mappings),institution_active=True,source_active=True,ownership="external",bound_source=scope.source_identifier,enrollment_status="active",enrollment_student=target_ids["student"],enrollment_offering=target_ids["offering"],mapping_version="SYNTHETIC-MAPPING-V1",binding_version="SYNTHETIC-BINDING-V1",target_revision="SYNTHETIC-HEAD-V1")
