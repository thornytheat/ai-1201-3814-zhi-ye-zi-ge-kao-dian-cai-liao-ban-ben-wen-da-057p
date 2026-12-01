from dataclasses import replace
from .contracts import clean_time


def handover_facts(finding, request):
    catalog = finding.candidate.row['attributes']

    cutoff = clean_time(catalog['submission_deadline'], 'submission_deadline')
    minutes = (cutoff - request.at).total_seconds()/60
    track = request.facts['candidate_track']
    stage = request.facts['phase']
    next_desk = 'late-submission-window' if minutes <= 60 else 'normal-materials-office'
    obligation = 'representative-verification' if track == 'enterprise-sponsored' else 'candidate-originals'
    return dict(finding.facts, time_until_submission_closes=minutes, review_location=next_desk,
                identity_evidence=obligation, notice_section=f'{stage}-rev-{catalog["notice_revision"]}')



def attach_handover(finding, request):
    if not finding.eligible:
        return finding
    facts = handover_facts(finding, request)
    return replace(finding, facts=facts)


def explain_limits(findings):
    descriptions = []
    for inspected in findings:
        if not inspected.eligible:
            descriptions.append(inspected.reason)
    return tuple(sorted(set(descriptions)))


from datetime import timedelta


def proof_end(row, request):
    anchor = request.at
    expires = anchor + timedelta(minutes=60)
    event = 'desk-recheck-period'
    that = row.get('attributes', {})
    stops = [('valid_until', row.get('valid_until'), 'published-effective-window')]
    stops.append(('submission_deadline', that.get('submission_deadline'), 'materials-window-cutoff'))
    for field, raw, explanation in stops:
        if raw is None:
            continue
        time = clean_time(raw, field)
        if time is None:
            return None, 'invalid_proof_expiry'
        if time < expires:
            expires, event = time, explanation
    if expires <= anchor:
        return None, event
    return expires, event


def validity_evidence(finding, request):
    if not finding.eligible:
        return finding
    closes, explanation = proof_end(finding.candidate.row, request)
    if closes is None:
        return replace(finding, eligible=False, reason=explanation, facts=None)
    payload = dict(finding.facts or {}, proof_expires=closes.isoformat(), proof_boundary=explanation)
    return replace(finding, facts=payload)
