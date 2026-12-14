"""Pure scenario decisions. No persistence/authentication/application integration."""
from dataclasses import dataclass
from .contracts import ContractError, Observation, ValidationContext, reference_key, validate


@dataclass(frozen=True)
class MappingEvidence:
    role: str
    reference: str
    target: str
    institution: str
    source_identifier: str
    approved: bool = False
    offering: str | None = None
    student: str | None = None
    definition: str | None = None
    definition_revision: str | None = None
    attempt: str | None = None


@dataclass(frozen=True)
class Scenario:
    institution: str
    source_identifier: str
    resource: str
    mappings: tuple[MappingEvidence,...] = ()
    institution_active: bool = False
    source_active: bool = False
    ownership: str = "unconfigured"
    bound_source: str | None = None
    enrollment_status: str = "unknown"
    enrollment_student: str | None = None
    enrollment_offering: str | None = None
    assessment_cancelled: bool = False
    deadline_confirmed: bool = False
    mapping_version: str | None = None
    reviewed_mapping_version: str | None = None
    binding_version: str | None = None
    reviewed_binding_version: str | None = None
    target_revision: str | None = None
    reviewed_target_revision: str | None = None
    ordering_verified: bool = False
    source_order: str = "unknown"
    governance_established: bool = False
    review_authorized: bool = False
    application_authorized: bool = False
    review_approved: bool = False


@dataclass(frozen=True)
class Decision:
    status: str
    reasons: tuple[str,...]
    application_eligible: bool = False
    student_visible: bool = False


def decision(status,*reasons): return Decision(status,tuple(dict.fromkeys(reasons)))


def required_references(body):
    refs={"offering":body["offering_ref"],"target":body["identity"]}
    if body["contract"]!="assessment_definition.v1":
        refs.update(student=body["student_ref"],definition=body["assessment_ref"],definition_revision=body["applicable_definition_revision"])
    if body.get("result_kind")=="attempt":
        refs.update(attempt=body["attempt_revision_ref"]["attempt_identity"],attempt_revision=body["attempt_revision_ref"])
    return refs


def mapping_decision(observation,state):
    body=observation.payload;resolved={}
    for role,reference in required_references(body).items():
        matches=[entry for entry in state.mappings if entry.role==role and entry.reference==reference_key(reference)]
        if len(matches)>1: return decision("conflicting","ambiguous_mapping"),{}
        if not matches: return decision("needs_review","mapping_unresolved"),{}
        entry=matches[0]
        if entry.institution!=state.institution or entry.source_identifier!=state.source_identifier: return decision("conflicting","mapping_scope_conflict"),{}
        if entry.approved is not True: return decision("needs_review","mapping_unapproved"),{}
        resolved[role]=entry
    offering=resolved["offering"].target
    for role,entry in resolved.items():
        if role not in ("offering","student") and entry.offering!=offering: return decision("conflicting","mapping_relationship_conflict"),{}
    if "student" in resolved:
        student=resolved["student"].target;definition=resolved["definition"].target
        if state.enrollment_student!=student or state.enrollment_offering!=offering: return decision("conflicting","enrollment_relationship_conflict"),{}
        for role in ("target","attempt","attempt_revision"):
            if role in resolved and (resolved[role].student!=student or resolved[role].definition!=definition): return decision("conflicting","mapping_relationship_conflict"),{}
        if resolved["definition_revision"].definition!=definition: return decision("conflicting","mapping_relationship_conflict"),{}
        pinned_roles=("target",) if body["contract"]=="assessment_attempt.v1" else ("attempt",)
        for role in pinned_roles:
            if role in resolved and resolved[role].definition_revision!=resolved["definition_revision"].target: return decision("conflicting","mapping_relationship_conflict"),{}
        if "attempt_revision" in resolved and resolved["attempt_revision"].definition_revision!=resolved["definition_revision"].target: return decision("conflicting","mapping_relationship_conflict"),{}
        if "attempt_revision" in resolved and resolved["attempt_revision"].attempt!=resolved["attempt"].target: return decision("conflicting","mapping_relationship_conflict"),{}
    return None,resolved


def unknown_clearance(old,new):
    def cleared(before,after):
        if isinstance(before,dict) and isinstance(after,dict): return any(cleared(value,after.get(key)) for key,value in before.items())
        return before is not None and before!="unknown" and (after is None or after=="unknown")
    return {key for key,value in old.items() if cleared(value,new.get(key))}


def reconcile(observation,state=None,*,previous=None,receipts=()):
    """Scenario facts are supplied by tests/callers; no real mapping or permission is verified."""
    body=observation.payload
    for receipt in receipts:
        if receipt.receipt_identity==observation.receipt_identity:
            return decision("duplicate","receipt_replay") if receipt.content_hash==observation.content_hash else decision("conflicting","receipt_content_conflict")
    reasons=list(observation.issues)
    if previous is not None:
        old=previous.payload
        if observation.scope[:3]!=previous.scope[:3]: return decision("conflicting","identity_scope_conflict")
        if observation.identity_key is not None and previous.identity_key is not None:
            if observation.identity_key!=previous.identity_key: return decision("conflicting","identity_changed")
            if body["source_revision"]==old["source_revision"]:
                if observation.content_hash==previous.content_hash: return decision("duplicate","source_revision_replay")
                if body["source_revision"] is not None: return decision("conflicting","revision_content_conflict")
        predecessor=body["change"]["supersedes_revision"]
        if predecessor is not None and predecessor["kind"]!="unresolved":
            expected=old["source_revision"] if predecessor["kind"]=="source_revision" else previous.content_hash
            if predecessor["value"]!=expected: return decision("conflicting","correction_lineage_conflict")
        cleared=unknown_clearance(old["facts"],body["facts"])
        if cleared and (body["change"]["kind"]!="retraction" or not cleared.issubset(body["change"]["retract_fields"])): return decision("conflicting","unapproved_unknown_clearance")
        if body["contract"]=="assessment_attempt.v1" and old["facts"]["attempt_sequence"] is not None and old["facts"]["attempt_sequence"]!=body["facts"]["attempt_sequence"]: return decision("conflicting","attempt_sequence_changed")
        if body["contract"]=="assessment_result.v1" and old["facts"]["result_state"] in ("unknown","not_graded") and body["facts"]["result_state"] in ("provisional","graded"): reasons.append("delayed_grading")
        if state is not None and state.ordering_verified is True and state.source_order=="older": return decision("conflicting","out_of_order")
        if state is None or state.ordering_verified is not True or state.source_order!="newer": reasons.append("ordering_unknown")
    if state is None:
        return decision("needs_review",*reasons) if reasons else decision("valid","structural_validation_only")
    expected_resource={"assessment_definition.v1":"assessment_definitions","assessment_attempt.v1":"assessment_attempts","assessment_result.v1":"assessment_results"}[body["contract"]]
    if state.institution!=observation.context.institution or state.source_identifier!=observation.context.source_identifier or state.resource!=expected_resource: return decision("conflicting","scenario_scope_conflict")
    if state.institution_active is not True or state.source_active is not True: return decision("ineligible_for_application","source_or_institution_inactive")
    if state.ownership!="external": return decision("ineligible_for_application","ownership_not_external")
    if state.bound_source!=state.source_identifier: return decision("ineligible_for_application","source_binding_unavailable")
    for current,reviewed,reason in ((state.target_revision,state.reviewed_target_revision,"stale_target"),(state.mapping_version,state.reviewed_mapping_version,"stale_mapping"),(state.binding_version,state.reviewed_binding_version,"stale_binding")):
        if reviewed is not None and current!=reviewed: return decision("conflicting",reason)
    if state.assessment_cancelled: return decision("ineligible_for_application","cancelled_assessment")
    if body["contract"]!="assessment_definition.v1" and state.enrollment_status!="active": return decision("ineligible_for_application","withdrawn_history_only" if state.enrollment_status=="withdrawn" else "enrollment_unresolved")
    mapping_problem,_=mapping_decision(observation,state)
    if mapping_problem: return mapping_problem
    if state.deadline_confirmed is True: reasons=[reason for reason in reasons if reason!="deadline_confirmation_required"]
    if state.governance_established is not True: reasons.append("governance_unresolved")
    if state.review_authorized is not True: reasons.append("review_authority_unresolved")
    if state.review_approved is not True: reasons.append("institutional_review_required")
    if reasons: return decision("needs_review",*reasons)
    if state.application_authorized is not True: return decision("ineligible_for_application","application_authority_unresolved")
    return decision("ineligible_for_application","offline_application_disabled")


def assess(payload,context,state=None,*,previous=None,receipts=()):
    try: observation=validate(payload,context)
    except ContractError as error: return decision("invalid",error.code)
    return reconcile(observation,state,previous=previous,receipts=receipts)
