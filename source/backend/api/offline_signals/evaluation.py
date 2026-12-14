"""Deterministic fictional scenario evaluation. CLI writes only a synthetic report.

From backend: python -B -m api.offline_signals.evaluation --output NEW_PATH.json
No Django startup, model fitting, provider access or academic persistence.
"""
from copy import deepcopy
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timedelta
from decimal import Decimal, localcontext, ROUND_HALF_EVEN
import hashlib
import json

from . import engine
from .. import synthetic_signal_fixtures as f

A = 'attention_signal'
N = 'no_signal'
I = 'insufficient_evidence'
C = 'invalid_or_conflicting'
U = 'not_evaluable'


@dataclass(frozen=True)
class Scenario:
    identifier: str
    category: str
    description: str
    evidence: tuple
    policy: dict
    context: engine.EvaluationContext
    expected: tuple[str, ...]
    expected_error: str | None = None


def catalog():
    """Expected states are authored literals, never calculated from engine output."""
    rows = []

    def add(name, category, description, scores, expected, *, transform=None, policy=None):
        data, config, context = f.scenario(scores)
        if policy:
            config.update(policy)
        if transform:
            data, context = transform(data, context)
        rows.append(Scenario('SYNTHETIC-' + name, category, description,
                             data, config, context, expected))

    def grades(fn):
        return lambda data, ctx: (tuple(fn(x) if x.kind == 'result' else x for x in data), ctx)

    def stale(data, ctx):
        old = f.iso(datetime.fromisoformat(ctx.evaluated_at) - timedelta(seconds=3601))
        return data, replace(ctx, coverage=tuple(replace(x, last_success_at=old, observed_through=old)
            if x.resource == 'assessment_results' else x for x in ctx.coverage))

    def missing(data, ctx):
        return tuple(f.missed(x, ctx) if x.kind == 'attempt' else x for x in data), ctx

    def conflict(data, ctx):
        grade = next(x for x in data if x.kind == 'result')
        return data + (replace(f.change(grade, raw_score='1'), reference='SYNTHETIC-CONFLICT'),), ctx

    add('DECLINE', 'positive', 'Strict 90,70,50 trajectory; submissions present.', (90,70,50), (A,N,A,N))
    add('IMPROVEMENT', 'negative', 'Improving above-expectation results.', (60,70,80), (N,N,N,N))
    add('ISOLATED-LOW', 'negative', 'A flat step prevents strict decline.', (80,80,20), (N,N,A,N))
    add('TWO-OBSERVATIONS', 'insufficient', 'Remove one result only; keep all dates and attempts.', (90,70,50), (I,N,N,I), transform=lambda d,c:(tuple(x for x in d if x.reference!='SYNTHETIC-RESULT-2'),c))
    add('UNKNOWN-MAX', 'insufficient', 'Unknown applicable maxima block performance.', (90,70,50), (I,N,I,I), transform=grades(lambda x:f.change(x,maximum_score=None)))
    add('INCOMPARABLE', 'insufficient', 'Comparison group is unconfirmed.', (90,70,50), (I,N,I,I), transform=grades(lambda x:replace(x,comparison_group='SYNTHETIC-OTHER')))
    add('UNKNOWN-PROVENANCE', 'insufficient', 'Source origin assertion is missing.', (90,70,50), (I,N,I,I), transform=grades(lambda x:replace(x,provenance='unknown',provenance_reference=None)))
    add('CONFLICT', 'conflicting', 'Different current content for the same identity.', (90,70,50), (C,C,C,C), transform=conflict)
    add('STALE', 'stale', 'Result source view exceeds freshness limit by one second.', (90,70,50), (U,N,U,I), transform=stale)
    add('UNPUBLISHED', 'unpublished', 'Protected grades are excluded without score disclosure.', (90,70,50), (U,N,U,I), transform=grades(lambda x:f.change(x,publication='unpublished')))
    add('MISSED', 'positive', 'Explicit fresh confirmed non-submission.', (60,70,80), (N,A,N,N), transform=missing)
    add('ABSENT-ATTEMPTS', 'insufficient', 'No attempt record is not confirmed non-submission.', (60,70,80), (N,I,N,I), transform=lambda d,c:(tuple(x for x in d if x.kind!='attempt'),c))
    add('MULTIPLE-SIGNALS', 'positive', 'Independent decline, missed work and below-expectation findings.', (90,70,50), (A,A,A,N), transform=missing)
    add('INCOMPLETE-ATTEMPT-FEED', 'insufficient', 'Attempt coverage cannot erase a supported grade pattern.', (90,70,50), (A,I,A,I), transform=lambda d,c:(d,replace(c,coverage=tuple(replace(x,complete=False) if x.resource=='assessment_attempts' else x for x in c.coverage))))
    add('ZERO', 'boundary', 'Genuine graded zeros are not missing.', (0,0,0), (N,N,A,N))
    for suffix, value, state in [('BELOW','54.99999999',A),('EQUAL','55',N),('ABOVE','55.00000001',N)]:
        add('EXPECTATION-'+suffix,'boundary','Strict comparison at eight decimal places.',(value,value,value),(N,N,state,N))
    for suffix, drop, state in [('BELOW','39.99999999',A),('EQUAL','40',A),('ABOVE','40.00000001',N)]:
        add('DROP-'+suffix,'sensitivity','Endpoint drop is inclusive at configured threshold.',(90,70,50),(state,N,A,N),policy={'decline_drop_pp':drop})
    add('MINIMUM-FOUR','sensitivity','Same three grades under four-observation requirement.',(90,70,50),(I,N,A,I),policy={'minimum_observations':4})
    add('SHORT-WINDOW','sensitivity','Two-day window excludes the first assessment.',(90,70,50),(I,N,A,I),policy={'window_seconds':2*86400})
    add('WINDOW-EDGE','boundary','First assessment exactly on three-day window boundary.',(90,70,50),(A,N,A,N),policy={'window_seconds':3*86400})
    add('FRESHNESS-EQUAL','boundary','Feed watermark exactly fifteen seconds old.',(90,70,50),(A,N,A,N),policy={'freshness_seconds':15})
    add('FRESHNESS-BELOW','sensitivity','Fourteen-second limit rejects fifteen-second-old feed.',(90,70,50),(U,U,U,I),policy={'freshness_seconds':14})
    add('EXPECTATION-LOW','sensitivity','Threshold 50: equality is not a breach.',(90,70,50),(A,N,N,N),policy={'expectation_threshold':'50'})
    add('EXPECTATION-HIGH','sensitivity','Threshold 75: two individually cited breaches.',(90,70,50),(A,N,A,N),policy={'expectation_threshold':'75'})

    for suffix, seconds, state in [('FUTURE',1,N),('EQUAL',0,N),('PAST',-60,A)]:
        def deadline(data,ctx,seconds=seconds):
            item = f.missed(next(x for x in data if x.kind=='attempt'),ctx)
            due=f.iso(datetime.fromisoformat(ctx.evaluated_at)+timedelta(seconds=seconds))
            item=f.with_deadline(item,due,'UTC')
            return (item,),replace(ctx,expected_submissions=(f.assessment_key(item),))
        add('DEADLINE-'+suffix,'boundary','Single authoritative deadline relative to checkpoint.',(60,70,80),(I,state,I,I),transform=deadline)
    add('WITHDRAWN','negative','Inactive enrollment cannot produce attention.',(90,70,50),(U,U,U,I),transform=lambda d,c:(d,replace(c,enrollment_active=False)))
    add('UNGRADED','insufficient','Pending grades are not zero.',(90,70,50),(I,N,I,I),transform=grades(lambda x:f.change(x,result_state='not_graded',raw_score=None,graded_at=None)))
    add('DATE-UNKNOWN','insufficient','Unknown assessment order prevents performance evaluation.',(90,70,50),(I,N,I,I),transform=grades(lambda x:replace(x,assessment_at=None)))
    for name,key,value in [('BOOLEAN-COUNT','minimum_observations',True),('NAN','expectation_threshold','NaN'),('ZERO-WINDOW','window_seconds',0),('UNSAFE-EXCLUSIONS','excluded_publication_states',())]:
        add('INVALID-'+name,'invalid_policy','Explicit invalid policy must raise PolicyError.',(90,70,50),('PolicyError',)*4,policy={key:value})
        rows[-1]=replace(rows[-1],expected_error='PolicyError')
    return tuple(rows)


def counterfactuals():
    """Each pair explicitly states changed rule indices; all others must retain status."""
    return (
        ('EXPECTATION-ABOVE','EXPECTATION-BELOW',(2,)),
        ('DECLINE','TWO-OBSERVATIONS',(0,2,3)),
        ('DEADLINE-FUTURE','DEADLINE-PAST',(1,)),
        ('IMPROVEMENT','MISSED',(1,)),
        ('DECLINE','UNPUBLISHED',(0,2,3)),
        ('DECLINE','STALE',(0,2,3)),
        ('DECLINE','UNKNOWN-MAX',(0,2,3)),
        ('DECLINE','INCOMPARABLE',(0,2,3)),
        ('DECLINE','MINIMUM-FOUR',(0,3)),
        ('DECLINE','INCOMPLETE-ATTEMPT-FEED',(1,3)),
    )


def trace_errors(scenario, report):
    """Independent checks against supplied canonical facts, not engine internals."""
    errors=[]
    inputs={x.reference:x for x in scenario.evidence}
    policy_hash=hashlib.sha256(engine.c.reference_key({**scenario.policy,
        **{key:tuple(sorted(scenario.policy[key])) for key in ('categories','excluded_result_states','excluded_participation_states','excluded_publication_states')}}).encode('utf8')).hexdigest()
    if report.operational or report.contains_predictions:errors.append('offline_boundary')
    if tuple(x.signal_type for x in report.outcomes)!=engine.RULES:errors.append('rule_inventory')
    for outcome in report.outcomes:
        if (outcome.policy_id,outcome.policy_version,outcome.evaluated_at)!=(scenario.policy['id'],scenario.policy['version'],engine.c.instant(scenario.context.evaluated_at)):errors.append('policy_or_checkpoint')
        if outcome.policy_hash!=policy_hash:errors.append('policy_hash')
        conditions=dict(outcome.condition)
        if conditions.get('freshness_seconds')!=str(scenario.policy['freshness_seconds']):errors.append('freshness_condition')
        if outcome.outcome==A:
            if not outcome.evidence:errors.append('unsupported_attention')
            required={'declining_performance':('method','minimum_observations','drop_threshold_pp'),
                'below_expectation':('scope','minimum_observations','minimum_breaches'),
                'confirmed_missing_submissions':('minimum_confirmed',)}
            if any(key not in conditions for key in required[outcome.signal_type]):errors.append('missing_rule_condition')
            expected_conditions={
                'declining_performance':{'method':scenario.policy['trend_method'],'minimum_observations':str(scenario.policy['minimum_observations']),'drop_threshold_pp':scenario.policy['decline_drop_pp']},
                'below_expectation':{'scope':scenario.policy['expectation_scope'],'minimum_observations':str(scenario.policy['expectation_minimum_observations']),'minimum_breaches':str(scenario.policy['expectation_minimum_breaches'])},
                'confirmed_missing_submissions':{'minimum_confirmed':str(scenario.policy['missing_minimum_count'])}}
            if any(conditions.get(k)!=v for k,v in expected_conditions[outcome.signal_type].items()):errors.append('incorrect_rule_condition')
            results=[x for x in scenario.evidence if x.kind=='result']
            if outcome.signal_type=='declining_performance':expected_refs={x.reference for x in results}
            elif outcome.signal_type=='below_expectation':
                expected_refs={x.reference for x in results if Decimal(x.observation.payload['facts']['raw_score'])*100 < Decimal(scenario.policy['expectation_threshold'])*Decimal(x.observation.payload['facts']['maximum_score'])}
            else:expected_refs={x.reference for x in scenario.evidence if x.kind=='attempt' and x.observation.payload['facts']['submission_state']=='not_submitted'}
            if {x.reference for x in outcome.evidence}!=expected_refs or len(outcome.evidence)!=len(expected_refs):errors.append('incomplete_support')
        for support in outcome.evidence:
            item=inputs.get(support.reference)
            if item is None:errors.append('unknown_reference');continue
            body=item.observation.payload; facts=body['facts']
            expected=(f.assessment_key(item),item.observation.content_hash,item.definition.content_hash,
                item.observation.context.source_identifier,body['source_revision'],item.provenance_reference,
                engine.c.instant(item.assessment_at),engine.c.instant(item.known_at),body['source_times']['updated_at'])
            actual=(support.assessment_reference,support.content_hash,support.definition_content_hash,
                support.source_identifier,support.source_revision,support.provenance_reference,
                support.assessment_at,support.known_at,support.source_updated_at)
            if actual!=expected:errors.append('support_identity_or_dates')
            if item.kind=='result':
                if facts['publication']!='published' or item.definition.payload['facts']['publication']!='published':errors.append('unpublished_disclosure')
                if (support.raw_score,support.maximum_score)!=(facts['raw_score'],facts['maximum_score']):errors.append('support_values')
                with localcontext() as arithmetic:
                    arithmetic.prec=34
                    percentage=(Decimal(facts['raw_score'])*100/Decimal(facts['maximum_score'])).quantize(Decimal('.00000001'),rounding=ROUND_HALF_EVEN)
                if support.normalized_percentage!=format(percentage,'.8f'):errors.append('normalization')
                if outcome.signal_type=='below_expectation' and support.expectation_threshold!=scenario.policy['expectation_threshold']:errors.append('expectation_condition')
            else:
                deadline=item.definition.payload['facts']['deadline']
                if (support.deadline,support.deadline_timezone,support.non_submission_confirmed_at)!=(deadline['instant'],deadline['timezone'],engine.c.instant(item.non_submission_confirmed_at)):errors.append('deadline_trace')
    forbidden={'probability','risk_score','failure_probability','confidence'}
    def keys(value):
        if isinstance(value,dict):
            for key,child in value.items():
                yield key
                yield from keys(child)
        elif isinstance(value,(tuple,list)):
            for child in value:yield from keys(child)
    if forbidden.intersection(keys(asdict(report))):errors.append('hidden_prediction')
    required_reasons={'UNKNOWN-MAX':'maximum_unknown','INCOMPARABLE':'comparability_unconfirmed',
        'UNKNOWN-PROVENANCE':'provenance_unknown','STALE':'source_stale',
        'UNPUBLISHED':'unpublished_evidence_excluded','UNGRADED':'ungraded_or_excused_evidence',
        'SHORT-WINDOW':'outside_evaluation_window'}
    reason=required_reasons.get(scenario.identifier.removeprefix('SYNTHETIC-'))
    if reason and not any(reason in x.missing_information+x.limitations for x in report.outcomes):errors.append('missing_exclusion_or_quality_reason')
    return sorted(set(errors))


def run_scenario(scenario):
    base={'identifier':scenario.identifier,'category':scenario.category,'description':scenario.description,
          'synthetic_evidence_references':[x.reference for x in scenario.evidence],
          'policy':deepcopy(scenario.policy),'expected':scenario.expected,'evaluated_at':scenario.context.evaluated_at}
    try:
        report=engine.evaluate(scenario.evidence,scenario.policy,scenario.context)
    except engine.PolicyError:
        base.update(actual=('PolicyError',)*4,trace_errors=[],outcomes=[],
                    passed=scenario.expected_error=='PolicyError' and scenario.expected==('PolicyError',)*4)
    else:
        actual=tuple(x.outcome for x in report.outcomes)
        errors=trace_errors(scenario,report)
        deterministic=report==engine.evaluate(tuple(reversed(scenario.evidence)),scenario.policy,scenario.context)
        if not deterministic:errors.append('order_or_determinism')
        base.update(actual=actual,trace_errors=errors,outcomes=asdict(report)['outcomes'],
                    passed=actual==scenario.expected and scenario.expected_error is None and not errors)
    return base


def evaluate_catalog(scenarios=None):
    rows=[run_scenario(row) for row in (catalog() if scenarios is None else scenarios)]
    indexed={row['identifier']:row for row in rows};pairs=[]
    for left,right,changes in counterfactuals():
        first=indexed.get('SYNTHETIC-'+left);second=indexed.get('SYNTHETIC-'+right)
        if first is None or second is None:continue
        actual=tuple(i for i,(a,b) in enumerate(zip(first['actual'],second['actual'])) if a!=b)
        pairs.append({'before':first['identifier'],'after':second['identifier'],
                      'expected_changed_rules':[engine.RULES[i] for i in changes],
                      'actual_changed_rules':[engine.RULES[i] for i in actual],
                      'passed':actual==changes and first['passed'] and second['passed']})
    return {'schema_version':'synthetic-warning-evaluation.v1','synthetic_only':True,
            'operational':False,'contains_predictions':False,
            'limitation':'Synthetic rule conformance, not predictive accuracy, sensitivity or institutional validation.',
            'scenarios':rows,'counterfactuals':pairs,
            'behavioral_inconsistencies':[row['identifier'] for row in rows if not row['passed']],
            'passed':all(row['passed'] for row in rows) and all(pair['passed'] for pair in pairs)}


def main():
    # Explicit CLI-only I/O; import/evaluation performs no writes or reads.
    import argparse
    from pathlib import Path
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',required=True,help='New synthetic JSON report; existing files are never overwritten.')
    args=parser.parse_args()
    report=evaluate_catalog()
    with Path(args.output).open('x',encoding='utf8',newline='\n') as stream:
        json.dump(report,stream,sort_keys=True,indent=2,allow_nan=False)
        stream.write('\n')
    print(json.dumps({'scenarios':len(report['scenarios']),'counterfactuals':len(report['counterfactuals']),'passed':report['passed']}))
    return 0 if report['passed'] else 1


if __name__=='__main__':
    raise SystemExit(main())
