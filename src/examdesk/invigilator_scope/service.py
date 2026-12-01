from .handover import attach_handover, validity_evidence
from .contracts import Finding, clean_time, number, private_groups, supports
from ..materials_retrieval.contracts import reachable


def admit(candidate, view, request, groups):
    row = candidate.row
    if candidate.identity in view.masked:
        return Finding(candidate, False, 'operational_hold')
    if not reachable(row, request):
        return Finding(candidate, False, 'outside_effective_scope')
    required = private_groups(row)
    if required and required.isdisjoint(groups):
        return Finding(candidate, False, 'restricted_material')
    attributes = row.get('attributes', {})
    reason, value, evidence = check(attributes, request.facts, request.at)
    if reason:
        return Finding(candidate, False, reason)
    return attach_handover(Finding(candidate, True, 'admissible', value, 'catalog', evidence), request)


def evaluate(candidates, view, request, groups):
    return [validity_evidence(admit(candidate, view, request, groups), request) for candidate in candidates]


def check(notice, question, at):
    exam = question.get('exam_type')
    track = question.get('candidate_track')
    phase = question.get('phase')
    if not exam or notice.get('exam_type') != exam:
        return 'examination_type_unconfirmed', None, None
    if not track or not supports(notice, track, 'candidate_tracks'):
        return 'candidate_track_not_covered', None, None
    if phase is None or notice.get('phase') != phase:
        return 'enrollment_phase_mismatch', None, None
    closes = clean_time(notice.get('submission_deadline'), 'submission_deadline')
    if closes is None or closes <= at:
        return 'submission_deadline_passed', None, None
    edition = number(notice, 'notice_revision', minimum=1, maximum=10000)
    if edition is None:
        return 'notice_revision_missing', None, None
    return None, edition, {'submission_deadline': closes.isoformat(), 'track': track, 'phase': phase}



def duty_review(findings, request):
    count = {}
    for finding in findings:
        if not finding.eligible:
            count[finding.reason] = count.get(finding.reason, 0) + 1
    result = {'observed':len(findings), 'admissible':len(findings)-sum(count.values())}
    if result['admissible']:
        return result
    missing = []
    intake = request.facts
    if 'exam_type' not in intake:
        missing.append('exam_type')
    if 'candidate_track' not in intake:
        missing.append('candidate_track')
    if 'phase' not in intake:
        missing.append('phase')
    highest = min(count, key=lambda reason: (-count[reason], reason), default='no_live_candidate')
    result.update(top_blocker=highest, unresolved_fields=missing, operator_action='请查明报考类别、考生身份通道和报名阶段')
    return result
