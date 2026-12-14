"""Pure explainable rules over supplied evidence. No predictions or academic actions."""
from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime,timedelta,timezone
from decimal import Decimal,localcontext,ROUND_HALF_EVEN
import hashlib
from ..offline_assessment import contracts as c

RULES=("declining_performance","confirmed_missing_submissions","below_expectation","evidence_quality")
CATEGORIES=("assignment","quiz","midterm","final_exam","project","laboratory","other","unknown")
POLICY_KEYS={"id","version","window_seconds","freshness_seconds","categories","comparison_group","normalization","trend_method","minimum_observations","decline_drop_pp","expectation_scope","expectation_threshold","assessment_thresholds","expectation_minimum_observations","expectation_minimum_breaches","missing_minimum_count","excluded_result_states","excluded_participation_states","excluded_publication_states"}


class PolicyError(ValueError): pass
class ContextError(ValueError): pass


@dataclass(frozen=True)
class Coverage:
    resource: str
    institution: str
    source_identifier: str
    offering_reference: str
    window_start: str | None
    observed_through: str | None
    last_success_at: str | None
    complete: bool | None = None
    confirmed: bool = False


@dataclass(frozen=True)
class EvaluationContext:
    evaluated_at: str
    institution: str
    source_identifier: str
    student_reference: str
    offering_reference: str
    enrollment_active: bool = False
    enrollment_confirmed: bool = False
    expectations_confirmed: bool = False
    expected_submissions: tuple[str,...] | None = None
    coverage: tuple[Coverage,...] = ()


@dataclass(frozen=True)
class Evidence:
    reference: str
    observation: c.Observation
    definition: c.Observation
    assessment_at: str | None
    known_at: str | None
    provenance: str = "unknown"
    provenance_reference: str | None = None
    lineage_confirmed: bool = False
    revision_selected: bool = False
    comparison_group: str | None = None
    zero_based: bool = False
    expectation_authoritative: bool = False
    submission_authoritative: bool = False
    deadline_authoritative: bool = False
    non_submission_confirmed_at: str | None = None

    @property
    def kind(self): return self.observation.payload["contract"].removeprefix("assessment_").removesuffix(".v1")


@dataclass(frozen=True)
class Support:
    reference: str
    assessment_reference: str
    assessment_at: str | None
    source_identifier: str
    source_revision: str | None
    content_hash: str
    definition_content_hash: str
    provenance_reference: str | None
    raw_score: str | None = None
    maximum_score: str | None = None
    normalized_percentage: str | None = None
    deadline: str | None = None
    deadline_timezone: str | None = None
    expectation_threshold: str | None = None
    known_at: str | None = None
    source_updated_at: str | None = None
    non_submission_confirmed_at: str | None = None


@dataclass(frozen=True)
class Outcome:
    signal_type: str
    outcome: str
    explanation: str
    evidence: tuple[Support,...]
    condition: tuple[tuple[str,str],...]
    limitations: tuple[str,...]
    missing_information: tuple[str,...]
    evaluated_at: str
    policy_id: str
    policy_version: str
    policy_hash: str


@dataclass(frozen=True)
class Report:
    outcomes: tuple[Outcome,...]
    operational: bool = False
    contains_predictions: bool = False

    def by_type(self,name): return next(row for row in self.outcomes if row.signal_type==name)


@dataclass(frozen=True)
class Prepared:
    original: Evidence
    observation: c.Observation
    body: dict
    definition: dict
    assessment: str
    assessment_at: datetime | None
    known_at: datetime | None
    issues: tuple[str,...]


def _unique(values): return tuple(sorted(set(values)))
def _time(value): return None if value is None else datetime.fromisoformat(c.instant(value))
def _iso(value): return value.astimezone(timezone.utc).isoformat(timespec="microseconds")


def _refkey(value):
    parsed=c.strict_json(value);c.ref(parsed)
    if c.reference_key(parsed)!=value: raise ContextError("noncanonical_reference")
    return value


def _sequence(value):
    if not isinstance(value,(tuple,list)): raise PolicyError("explicit_sequence_required")
    return tuple(value)


def _policy(policy):
    try:
        result=deepcopy(c.obj(policy,POLICY_KEYS))
        for key in ("id","version","comparison_group"):c.text(result[key],128)
        for key in ("window_seconds","freshness_seconds","minimum_observations","expectation_minimum_observations","expectation_minimum_breaches","missing_minimum_count"):
            if type(result[key]) is not int or result[key]<1: raise PolicyError("positive_policy_integer_required")
        if result["minimum_observations"]<3: raise PolicyError("consecutive_trend_needs_multiple_changes")
        if result["expectation_minimum_breaches"]>result["expectation_minimum_observations"]: raise PolicyError("ambiguous_expectation_counts")
        c.choice(result["normalization"],("zero_based_percent_8dp_half_even_v1",))
        c.choice(result["trend_method"],("strict_window_consecutive_drop",))
        categories=_sequence(result["categories"])
        if not categories or len(set(categories))!=len(categories): raise PolicyError("invalid_categories")
        for value in categories:c.choice(value,CATEGORIES)
        result["categories"]=tuple(sorted(categories))
        for field,required in (("excluded_result_states",{"unknown","not_graded","provisional","excused","exempt"}),("excluded_participation_states",{"unknown","excused","exempt"}),("excluded_publication_states",{"unknown","unpublished"})):
            values=_sequence(result[field])
            if len(set(values))!=len(values) or set(values)!=required: raise PolicyError("safety_exclusions_required")
            result[field]=tuple(sorted(values))
        drop=c.decimal(result["decline_drop_pp"])
        if drop is None or not 0<Decimal(drop)<=100: raise PolicyError("invalid_decline_threshold")
        result["decline_drop_pp"]=drop
        c.choice(result["expectation_scope"],("course_threshold","per_assessment"))
        thresholds=_sequence(result["assessment_thresholds"]);converted={}
        for pair in thresholds:
            if not isinstance(pair,(tuple,list)) or len(pair)!=2: raise PolicyError("invalid_assessment_threshold")
            key,value=pair;_refkey(key);value=c.decimal(value)
            if key in converted or value is None or not 0<=Decimal(value)<=100: raise PolicyError("invalid_assessment_threshold")
            converted[key]=value
        if result["expectation_scope"]=="course_threshold":
            threshold=c.decimal(result["expectation_threshold"])
            if threshold is None or not 0<=Decimal(threshold)<=100 or thresholds: raise PolicyError("ambiguous_expectation_policy")
            result["expectation_threshold"]=threshold
        elif result["expectation_threshold"] is not None or not thresholds: raise PolicyError("ambiguous_expectation_policy")
        result["assessment_thresholds"]=tuple(sorted(converted.items()))
        return result,hashlib.sha256(c.reference_key(result).encode("utf8")).hexdigest()
    except (c.ContractError,ContextError,TypeError,OverflowError): raise PolicyError("invalid_policy") from None


def _context(context,policy):
    if not isinstance(context,EvaluationContext):raise ContextError("evaluation_context_required")
    try:
        cutoff=_time(context.evaluated_at)
        if cutoff is None:raise ContextError("evaluation_timestamp_required")
        start=cutoff-timedelta(seconds=policy["window_seconds"])
        for value in (context.institution,context.source_identifier):c.text(value,255)
        _refkey(context.student_reference);_refkey(context.offering_reference)
        if context.expected_submissions is not None:
            if not isinstance(context.expected_submissions,tuple) or len(set(context.expected_submissions))!=len(context.expected_submissions):raise ContextError("ambiguous_expectation_scope")
            for key in context.expected_submissions:_refkey(key)
        if not isinstance(context.coverage,tuple):raise ContextError("explicit_coverage_required")
        return cutoff,start
    except (c.ContractError,TypeError,ValueError,OverflowError) as error:
        if isinstance(error,ContextError):raise
        raise ContextError("invalid_evaluation_context") from None


def _prepare(items,context,cutoff):
    prepared=[];errors=[];limitations=[];seen={};definitions={};references={}
    for item in sorted(items,key=lambda row:row.reference if isinstance(row,Evidence) and isinstance(row.reference,str) else ""):
        try:
            if not isinstance(item,Evidence):raise c.ContractError("normalized_evidence_required")
            c.text(item.reference,128)
            if item.reference in references:
                if references[item.reference]==item:limitations.append("duplicate_evidence_ignored");continue
                raise c.ContractError("duplicate_evidence_reference")
            references[item.reference]=item
            observation=c.validate(item.observation.payload,item.observation.context)
            definition=c.validate_definition(item.definition.payload,item.definition.context)
            if item.observation.content_hash!=observation.content_hash or item.definition.content_hash!=definition.content_hash:raise c.ContractError("evidence_hash_conflict")
            body=observation.payload;df=definition.payload
            if body["contract"] not in ("assessment_result.v1","assessment_attempt.v1"):raise c.ContractError("unsupported_evidence_type")
            for row in (observation,definition):
                if row.context.institution!=context.institution or row.context.source_identifier!=context.source_identifier:raise c.ContractError("evidence_scope_conflict")
            if c.reference_key(body["student_ref"])!=context.student_reference or c.reference_key(body["offering_ref"])!=context.offering_reference or c.reference_key(df["offering_ref"])!=context.offering_reference:raise c.ContractError("evidence_scope_conflict")
            if df["identity"]["ref"]!=body["assessment_ref"]:raise c.ContractError("definition_reference_conflict")
            issues=[]
            locator=body["applicable_definition_revision"]["revision"]
            if locator["kind"]=="unresolved":issues.append("definition_revision_unknown")
            else:
                expected=df["source_revision"] if locator["kind"]=="source_revision" else definition.content_hash
                if locator["value"]!=expected:raise c.ContractError("definition_revision_conflict")
            if item.revision_selected is not True:limitations.append("revision_not_selected");continue
            if item.provenance not in ("local","imported") or not item.provenance_reference:issues.append("provenance_unknown")
            else:c.text(item.provenance_reference,128)
            if item.lineage_confirmed is not True:issues.append("revision_lineage_unconfirmed")
            if observation.identity_key is None or any(reason not in ("negative_score","above_maximum","deadline_confirmation_required") for reason in observation.issues+definition.issues):issues.append("canonical_evidence_unresolved")
            known=_time(item.known_at)
            if known is None:issues.append("known_time_unknown")
            if known is not None and known>cutoff:issues.append("evidence_after_cutoff")
            for row in (body,df):
                updated=_time(row["source_times"]["updated_at"])
                if updated is None:issues.append("source_update_unknown")
                elif updated>cutoff:issues.append("evidence_after_cutoff")
                elif known is not None and updated>known:raise c.ContractError("source_known_time_conflict")
                effective=_time(row["source_times"]["effective_at"])
                if effective is not None and effective>cutoff:issues.append("evidence_after_cutoff")
            for field in ("graded_at","submitted_at"):
                event=_time(body["facts"].get(field))
                if event is not None and event>cutoff:issues.append("evidence_after_cutoff")
                elif event is not None and known is not None and event>known:raise c.ContractError("event_known_time_conflict")
            try:assessed=_time(item.assessment_at)
            except c.ContractError:assessed=None;issues.append("assessment_date_precision_unknown")
            assessment=c.reference_key(body["assessment_ref"])
            row=Prepared(item,observation,body,df,assessment,assessed,known,_unique(issues))
            key=observation.scope
            if key in seen:
                old=seen[key]
                if old.observation.content_hash!=observation.content_hash:raise c.ContractError("conflicting_current_revisions")
                if replace_reference(old.original)!=replace_reference(item) or old.issues!=row.issues:raise c.ContractError("conflicting_evidence_context")
                limitations.append("duplicate_evidence_ignored");continue
            seen[key]=row
            defkey=(definition.scope,df["source_revision"] if df["source_revision"] is not None else definition.content_hash)
            if defkey in definitions and definitions[defkey]!=definition.content_hash:raise c.ContractError("definition_revision_content_conflict")
            definitions[defkey]=definition.content_hash
            prepared.append(row)
        except (c.ContractError,AttributeError,TypeError):errors.append("invalid_or_conflicting_evidence")
    grouped={}
    for row in prepared:
        if row.original.kind=="result":
            if row.assessment in grouped and grouped[row.assessment]!=row.observation.identity_key:errors.append("multiple_results_for_assessment")
            grouped[row.assessment]=row.observation.identity_key
    return prepared,_unique(errors),_unique(limitations)


def replace_reference(item):
    # Retry aliases may change transport receipts, never semantic facts or the
    # supplemental provenance/knowledge/comparability evidence used by a rule.
    return (item.observation.content_hash,item.definition.content_hash)+tuple(getattr(item,field) for field in item.__dataclass_fields__ if field not in ("reference","observation","definition"))


def _coverage(context,resources,policy,cutoff,start):
    missing=[];status="insufficient_evidence"
    for resource in resources:
        rows=[row for row in context.coverage if isinstance(row,Coverage) and row.resource==resource]
        if len(rows)>1:return ("ambiguous_coverage",),"invalid_or_conflicting"
        if not rows:missing.append("coverage_unknown");continue
        row=rows[0]
        if row.institution!=context.institution or row.source_identifier!=context.source_identifier or row.offering_reference!=context.offering_reference:return ("coverage_scope_conflict",),"invalid_or_conflicting"
        if row.confirmed is not True or row.complete is not True:missing.append("coverage_incomplete")
        try:
            success=_time(row.last_success_at);through=_time(row.observed_through);covered_start=_time(row.window_start)
            if success is None or through is None:missing.append("source_update_missing")
            elif success>cutoff or through>cutoff:return ("future_coverage_timestamp",),"invalid_or_conflicting"
            elif through>success or (covered_start is not None and covered_start>through):return ("coverage_time_conflict",),"invalid_or_conflicting"
            elif (cutoff-success).total_seconds()>policy["freshness_seconds"] or (cutoff-through).total_seconds()>policy["freshness_seconds"]:missing.append("source_stale");status="not_evaluable"
            if covered_start is None or covered_start>start:missing.append("coverage_window_incomplete")
        except c.ContractError:return ("invalid_coverage_timestamp",),"invalid_or_conflicting"
    return _unique(missing),status


def _support(row,percentage=None,deadline=None,threshold=None):
    facts=row.body["facts"]
    return Support(row.original.reference,row.assessment,_iso(row.assessment_at) if row.assessment_at else None,row.observation.context.source_identifier,row.body["source_revision"],row.observation.content_hash,row.original.definition.content_hash,row.original.provenance_reference,facts.get("raw_score"),facts.get("maximum_score"),percentage,_iso(deadline) if deadline else None,row.definition["facts"]["deadline"]["timezone"] if deadline else None,threshold,known_at=_iso(row.known_at) if row.known_at else None,source_updated_at=row.body["source_times"]["updated_at"],non_submission_confirmed_at=c.instant(row.original.non_submission_confirmed_at) if deadline else None)


def _grades(rows,policy,cutoff,start):
    eligible=[];missing=[];limits=[];protected=False;after_cutoff=False
    for row in rows:
        if row.original.kind!="result" or row.definition["facts"]["category"] not in policy["categories"]:continue
        if row.issues:missing.extend(row.issues);after_cutoff|="evidence_after_cutoff" in row.issues;continue
        facts=row.body["facts"];definition=row.definition["facts"]
        if facts["publication"] in policy["excluded_publication_states"] or definition["publication"] in policy["excluded_publication_states"]:protected=True;missing.append("unpublished_evidence_excluded");continue
        if definition["availability"]!="available":missing.append("assessment_availability_unknown");continue
        if facts["result_state"] in policy["excluded_result_states"]:missing.append("ungraded_or_excused_evidence");continue
        if row.assessment_at is None:missing.append("assessment_date_unknown");continue
        if row.assessment_at>cutoff:missing.append("evidence_after_cutoff");after_cutoff=True;continue
        if row.assessment_at<start:limits.append("outside_evaluation_window");continue
        if facts["score_kind"]!="numeric" or facts["raw_score"] is None:missing.append("comparable_score_unavailable");continue
        if facts["maximum_score"] is None:missing.append("maximum_unknown");continue
        if row.original.zero_based is not True or row.original.comparison_group!=policy["comparison_group"]:missing.append("comparability_unconfirmed");continue
        score=Decimal(facts["raw_score"]);maximum=Decimal(facts["maximum_score"])
        if score<0 or score>maximum:missing.append("score_anomaly_excluded");continue
        with localcontext() as arithmetic:
            arithmetic.prec=34
            percentage=(Decimal(100)*score/maximum).quantize(Decimal("0.00000001"),rounding=ROUND_HALF_EVEN)
        eligible.append((row,percentage))
    eligible.sort(key=lambda pair:(pair[0].assessment_at,pair[0].original.reference))
    return eligible,_unique(missing),_unique(limits),protected or after_cutoff


def monotonic_change(values, threshold, *, decreasing):
    """Require at least three ordered observations with a strict change at each step."""
    direction = -1 if decreasing else 1
    return (len(values) >= 3 and direction * (values[-1] - values[0]) >= threshold
            and all(direction * (right - left) > 0 for left, right in zip(values, values[1:])))


def evaluate(evidence,policy,context):
    config,policy_hash=_policy(policy);cutoff,start=_context(context,config)
    if not isinstance(evidence,(tuple,list)):raise ContextError("explicit_evidence_collection_required")
    rows,errors,limits=_prepare(evidence,context,cutoff)
    def outcome(rule,state,support=(),missing=(),condition=(),extra_limits=()):
        messages={"attention_signal":{"declining_performance":"Comparable published results are declining under the configured rule.","confirmed_missing_submissions":"A confirmed submission deadline was missed.","below_expectation":"Recent results are below the configured expectation."},"no_signal":"The configured condition was not met.","insufficient_evidence":"Insufficient evidence to assess progress.","invalid_or_conflicting":"Evidence is invalid or conflicting.","not_evaluable":"Evidence cannot be evaluated at this checkpoint."}
        message=messages[state][rule] if state=="attention_signal" else messages[state]
        resources=("assessment_definitions","assessment_attempts") if rule=="confirmed_missing_submissions" else (("assessment_definitions","assessment_results") if rule!="evidence_quality" else ("assessment_definitions","assessment_attempts","assessment_results"))
        trace=[("freshness_seconds",str(config["freshness_seconds"]))]
        for resource in resources:
            coverage=[row for row in context.coverage if isinstance(row,Coverage) and row.resource==resource]
            if len(coverage)==1:
                for field in ("window_start","observed_through","last_success_at"):
                    try:value=c.instant(getattr(coverage[0],field))
                    except c.ContractError:continue
                    if value is not None:trace.append((resource+"."+field,value))
        if rule=="confirmed_missing_submissions":condition=tuple((key,value) for key,value in condition if key not in ("normalization","comparison_group"))
        return Outcome(rule,state,message,tuple(support),tuple(condition)+tuple(trace),_unique(limits+tuple(extra_limits)),_unique(missing),_iso(cutoff),config["id"],config["version"],policy_hash)
    if errors:return Report(tuple(outcome(rule,"invalid_or_conflicting",missing=errors) for rule in RULES))
    if context.enrollment_active is not True or context.enrollment_confirmed is not True:
        return Report(tuple(outcome(rule,"insufficient_evidence" if rule=="evidence_quality" else "not_evaluable",missing=("active_enrollment_unconfirmed",)) for rule in RULES))
    if context.expectations_confirmed is not True:
        return Report(tuple(outcome(rule,"insufficient_evidence",missing=("expectations_unconfirmed",)) for rule in RULES))
    grade_coverage,grade_status=_coverage(context,("assessment_definitions","assessment_results"),config,cutoff,start)
    grades,grade_missing,grade_limits,protected=_grades(rows,config,cutoff,start)
    support=tuple(_support(row,format(value,".8f")) for row,value in grades)
    condition=(("window_start",_iso(start)),("window_end",_iso(cutoff)),("normalization",config["normalization"]),("comparison_group",config["comparison_group"]))
    # Deliberate policy exclusions differ from unknown potentially relevant work.
    # An unknown intervening result cannot manufacture a consecutive trajectory
    # or a reassuring negative finding by simply falling out of the denominator.
    blocking_grade_missing=tuple(reason for reason in grade_missing if reason not in ("unpublished_evidence_excluded","ungraded_or_excused_evidence"))
    if grade_coverage:
        trend=outcome("declining_performance",grade_status,missing=grade_coverage,condition=condition)
        expected=outcome("below_expectation",grade_status,missing=grade_coverage,condition=condition)
    elif blocking_grade_missing:
        status="not_evaluable" if "evidence_after_cutoff" in blocking_grade_missing else "insufficient_evidence"
        trend=outcome("declining_performance",status,support,grade_missing,condition,grade_limits)
        expected=outcome("below_expectation",status,support,grade_missing,condition,grade_limits)
    else:
        if len(grades)<config["minimum_observations"]:
            trend=outcome("declining_performance","not_evaluable" if protected else "insufficient_evidence",support,grade_missing+("insufficient_graded_observations",),condition,grade_limits)
        elif len({row.assessment_at for row,value in grades})!=len(grades):trend=outcome("declining_performance","insufficient_evidence",missing=("assessment_order_ambiguous",),condition=condition)
        else:
            drop=grades[0][1]-grades[-1][1]
            declining=monotonic_change([value for _, value in grades], Decimal(config["decline_drop_pp"]), decreasing=True)
            trend=outcome("declining_performance","attention_signal" if declining else "no_signal",support,grade_missing,condition+(("method",config["trend_method"]),("minimum_observations",str(config["minimum_observations"])),("eligible_observations",str(len(grades))),("drop_threshold_pp",config["decline_drop_pp"]),("observed_drop_pp",format(drop,".8f"))),grade_limits)
        thresholds=dict(config["assessment_thresholds"]);breaches=[];expectation_missing=[]
        for row,value in grades:
            threshold=config["expectation_threshold"] if config["expectation_scope"]=="course_threshold" else thresholds.get(row.assessment)
            if threshold is None:expectation_missing.append("expectation_threshold_unknown")
            elif value<Decimal(threshold):breaches.append(_support(row,format(value,".8f"),threshold=threshold))
        if len(grades)<config["expectation_minimum_observations"] or expectation_missing:
            expected=outcome("below_expectation","not_evaluable" if protected and not grades else "insufficient_evidence",missing=grade_missing+tuple(expectation_missing)+("insufficient_graded_observations",),condition=condition)
        else:expected=outcome("below_expectation","attention_signal" if len(breaches)>=config["expectation_minimum_breaches"] else "no_signal",breaches,grade_missing,condition+(("scope",config["expectation_scope"]),("minimum_observations",str(config["expectation_minimum_observations"])),("eligible_observations",str(len(grades))),("minimum_breaches",str(config["expectation_minimum_breaches"])),("observed_breaches",str(len(breaches)))),grade_limits)
    missing_coverage,missing_status=_coverage(context,("assessment_definitions","assessment_attempts"),config,cutoff,start)
    missing_info=[];confirmed=[]
    if missing_coverage:missing_info.extend(missing_coverage)
    elif context.expected_submissions is None:missing_info.append("expected_submission_scope_unknown")
    else:
        for assessment in sorted(context.expected_submissions):
            candidates=[row for row in rows if row.original.kind=="attempt" and row.assessment==assessment]
            if not candidates:missing_info.append("attempt_record_missing");continue
            if len(candidates)!=1:missing_info.append("attempt_selection_unconfigured");continue
            row=candidates[0];facts=row.body["facts"];df=row.definition["facts"]
            if df["category"] not in config["categories"]:continue
            if row.issues:missing_info.extend(row.issues);continue
            if df["publication"] in config["excluded_publication_states"] or df["availability"]!="available":missing_info.append("unpublished_or_unavailable_definition");continue
            if facts["participation_state"] in config["excluded_participation_states"]:
                if facts["participation_state"]=="unknown":missing_info.append("expectation_unknown")
                continue
            if row.original.expectation_authoritative is not True or row.original.submission_authoritative is not True:missing_info.append("submission_authority_unconfirmed");continue
            if facts["submission_state"]=="submitted":continue
            if facts["submission_state"]!="not_submitted":missing_info.append("submission_state_unknown");continue
            if facts["due_context"]["kind"]!="definition":missing_info.append("applicable_deadline_unknown");continue
            if row.original.deadline_authoritative is not True or df["deadline"]["precision"]!="instant":missing_info.append("applicable_deadline_unknown");continue
            due=_time(df["deadline"]["instant"])
            if due is None:missing_info.append("applicable_deadline_unknown");continue
            if due<start or due>=cutoff:continue
            try:confirmed_at=_time(row.original.non_submission_confirmed_at)
            except c.ContractError:missing_info.append("submission_confirmation_unknown");continue
            if confirmed_at is None or confirmed_at<due or confirmed_at>cutoff or (cutoff-confirmed_at).total_seconds()>config["freshness_seconds"]:missing_info.append("submission_confirmation_unknown");continue
            through=_time(next(record for record in context.coverage if record.resource=="assessment_attempts").observed_through)
            if through<confirmed_at or row.known_at is None or row.known_at<confirmed_at:missing_info.append("submission_confirmation_uncovered");continue
            confirmed.append(_support(row,deadline=due))
    if missing_coverage:missing=outcome("confirmed_missing_submissions",missing_status,missing=missing_info,condition=condition)
    elif len(confirmed)>=config["missing_minimum_count"]:missing=outcome("confirmed_missing_submissions","attention_signal",confirmed,missing_info,condition+(("minimum_confirmed",str(config["missing_minimum_count"])),("confirmed_observations",str(len(confirmed)))))
    elif missing_info:missing=outcome("confirmed_missing_submissions","not_evaluable" if "evidence_after_cutoff" in missing_info else "insufficient_evidence",missing=missing_info,condition=condition)
    else:missing=outcome("confirmed_missing_submissions","no_signal",condition=condition+(("minimum_confirmed",str(config["missing_minimum_count"])),))
    quality_missing=grade_coverage+grade_missing+tuple(missing_info)
    if len(grades)<config["minimum_observations"]:quality_missing+=("insufficient_graded_observations",)
    quality_state="invalid_or_conflicting" if grade_status=="invalid_or_conflicting" or missing_status=="invalid_or_conflicting" else ("insufficient_evidence" if quality_missing else "no_signal")
    quality=outcome("evidence_quality",quality_state,missing=quality_missing,condition=condition,extra_limits=grade_limits)
    return Report((trend,missing,expected,quality))
