"""Entirely fictional offline evidence/policies. No database or real student records."""
from dataclasses import replace
from datetime import datetime,timedelta,timezone
from . import synthetic_assessment_fixtures as contracts
from .offline_assessment import contracts as c
from .offline_signals.engine import Coverage,EvaluationContext,Evidence

CHECKPOINT="2026-10-31T12:00:00+00:00"
GROUP="SYNTHETIC-ZERO-BASED-QUIZZES"


def iso(value):return value.astimezone(timezone.utc).isoformat(timespec="microseconds")
def reference_key(identifier):return c.reference_key({"context":"SYNTHETIC-CONTEXT","id":identifier})
def assessment_key(item):return c.reference_key(item.observation.payload["assessment_ref"])


def policy():
    return {"id":"SYNTHETIC-SIGNAL-POLICY","version":"synthetic-v1","window_seconds":7*86400,"freshness_seconds":3600,"categories":("quiz",),"comparison_group":GROUP,"normalization":"zero_based_percent_8dp_half_even_v1","trend_method":"strict_window_consecutive_drop","minimum_observations":3,"decline_drop_pp":"20","expectation_scope":"course_threshold","expectation_threshold":"55","assessment_thresholds":(),"expectation_minimum_observations":2,"expectation_minimum_breaches":1,"missing_minimum_count":1,"excluded_result_states":("unknown","not_graded","provisional","excused","exempt"),"excluded_participation_states":("unknown","excused","exempt"),"excluded_publication_states":("unknown","unpublished")}


def _observation(body):return c.validate(contracts.seal(body),contracts.context())


def change(item,**facts):
    body=item.observation.payload;body["facts"].update(facts)
    return replace(item,observation=_observation(body))


def scenario(scores=(60,70,80),*,maxima=None):
    config=policy();cutoff=datetime.fromisoformat(CHECKPOINT);evidence=[];expected=[]
    maxima=tuple(100 for value in scores) if maxima is None else maxima
    for index,(score,maximum) in enumerate(zip(scores,maxima)):
        at=cutoff-timedelta(days=len(scores)-index)
        df=contracts.definition(category="quiz",score_kind="numeric",maximum_score=str(maximum),publication="published",availability="available",deadline={"precision":"instant","date":None,"instant":iso(at),"timezone":"UTC"})
        df["identity"]["ref"]["id"]="SYNTHETIC-ASSESSMENT-"+str(index)
        df["source_revision"]="synthetic-definition-"+str(index)
        df["source_times"]["updated_at"]=iso(at-timedelta(hours=1))
        definition=c.validate_definition(contracts.seal(df),contracts.context())
        definition_ref={"definition_ref":df["identity"]["ref"],"revision":{"kind":"source_revision","value":df["source_revision"]}}
        expected.append(c.reference_key(df["identity"]["ref"]))
        for kind in ("result","attempt"):
            if kind=="result":body=contracts.result(result_state="graded",score_kind="numeric",raw_score=str(score),maximum_score=str(maximum),graded_at=iso(at+timedelta(hours=1)),publication="published")
            else:body=contracts.attempt(submission_state="submitted",submitted_at=iso(at-timedelta(minutes=1)),participation_state="expected")
            body["identity"]["ref"]["id"]="SYNTHETIC-"+kind.upper()+"-"+str(index)
            body["assessment_ref"]=df["identity"]["ref"];body["applicable_definition_revision"]=definition_ref
            body["source_times"]["updated_at"]=iso(at+timedelta(hours=1))
            evidence.append(Evidence(reference="SYNTHETIC-"+kind.upper()+"-"+str(index),observation=_observation(body),definition=definition,assessment_at=iso(at),known_at=iso(at+timedelta(hours=2)),provenance="imported",provenance_reference="SYNTHETIC-PROVENANCE-"+kind+"-"+str(index),lineage_confirmed=True,revision_selected=True,comparison_group=GROUP,zero_based=True,expectation_authoritative=True,submission_authoritative=True,deadline_authoritative=True))
    scope=contracts.context();offering=c.reference_key(contracts.ref("OFFERING"))
    watermark=iso(cutoff-timedelta(seconds=15))
    coverage=tuple(Coverage(resource,scope.institution,scope.source_identifier,offering,iso(cutoff-timedelta(seconds=config["window_seconds"])),watermark,watermark,True,True) for resource in ("assessment_definitions","assessment_attempts","assessment_results"))
    context=EvaluationContext(CHECKPOINT,scope.institution,scope.source_identifier,c.reference_key(contracts.ref("STUDENT")),offering,True,True,True,tuple(expected),coverage)
    return tuple(evidence),config,context


def missed(item,context):
    cutoff=datetime.fromisoformat(context.evaluated_at)
    body=item.observation.payload
    body["facts"].update(submission_state="not_submitted",submitted_at=None,participation_state="expected",due_context={"kind":"definition","definition_revision":body["applicable_definition_revision"]})
    body["source_revision"]="synthetic-missing-confirmation"
    confirmation=iso(cutoff-timedelta(seconds=30))
    body["source_times"]["updated_at"]=confirmation
    return replace(item,observation=_observation(body),known_at=iso(cutoff-timedelta(seconds=20)),non_submission_confirmed_at=confirmation)


def with_deadline(item,instant,zone,*,date_only=None):
    definition=item.definition.payload
    definition["source_revision"]="synthetic-deadline-version"
    definition["facts"]["deadline"]={"precision":"date_only" if date_only else "instant","date":date_only,"instant":instant,"timezone":zone}
    normalized=c.validate_definition(contracts.seal(definition),contracts.context())
    body=item.observation.payload
    body["applicable_definition_revision"]={"definition_ref":body["assessment_ref"],"revision":{"kind":"source_revision","value":definition["source_revision"]}}
    if body["facts"]["due_context"]["kind"]!="unknown":body["facts"]["due_context"]["definition_revision"]=body["applicable_definition_revision"]
    return replace(item,definition=normalized,observation=_observation(body))
