"""Candidate-facing supplement statement.

The statement is assembled from public publications only.  Records that carry
authorization groups belong to the internal handbook and are never recalled or
ranked for this view, even when a privileged duty operator looks the material
up on the candidate's behalf.  A public notice that names a material but omits
applicability conditions cannot be confirmed; it is marked ``pending`` (待复核)
instead of holding back the entries that can be confirmed from public text.
"""

from ..invigilator_scope.contracts import clean_time, number
from ..materials_retrieval.service import retrieve

PUBLIC_GROUPS = frozenset()

CONFIRMED = 'confirmed'
PENDING = 'pending'
CLARIFY = 'clarify'
EXCLUDED = 'excluded'

STATUS_LABELS = {PENDING: '待复核', CLARIFY: '待考生澄清'}


def _revision(row):
    value = number(row.get('attributes', {}), 'notice_revision', minimum=1, maximum=10000)
    return int(value) if value is not None else None


def assess(row, request):
    """Judge one public record using public data alone.

    Returns ``(status, details)``.  A record is only ``confirmed`` when every
    applicability field is present in the public row and matches the candidate;
    a missing public field makes it ``pending``; a public field that plainly
    contradicts the candidate excludes it; and a missing candidate fact makes
    it a ``clarify`` item.  Nothing is borrowed from restricted records.
    """
    attributes = row.get('attributes', {})
    if not isinstance(attributes, dict):
        attributes = {}
    facts = request.facts
    missing_public = []
    clarify = []

    exam = attributes.get('exam_type')
    if isinstance(exam, str) and exam:
        if facts.get('exam_type'):
            if facts['exam_type'] != exam:
                return EXCLUDED, {}
        else:
            clarify.append('exam_type')
    else:
        missing_public.append('exam_type')

    tracks = attributes.get('candidate_tracks')
    if isinstance(tracks, list) and tracks and all(isinstance(part, str) for part in tracks):
        track = facts.get('candidate_track')
        if track:
            if track not in tracks:
                return EXCLUDED, {}
        else:
            clarify.append('candidate_track')
    else:
        missing_public.append('candidate_tracks')

    stage = attributes.get('phase')
    if isinstance(stage, str) and stage:
        if facts.get('phase'):
            if facts['phase'] != stage:
                return EXCLUDED, {}
        else:
            clarify.append('phase')
    else:
        missing_public.append('phase')

    closes = clean_time(attributes.get('submission_deadline'), 'submission_deadline')
    if closes is None:
        missing_public.append('submission_deadline')
    elif closes <= request.at:
        return EXCLUDED, {}
    if number(attributes, 'notice_revision', minimum=1, maximum=10000) is None:
        missing_public.append('notice_revision')

    if missing_public:
        return PENDING, {'missing_public_basis': missing_public}
    if clarify:
        return CLARIFY, {'clarify': sorted(set(clarify))}
    return CONFIRMED, {}


def _entry(original, excerpt, span, status, details):
    attributes = original.get('attributes', {})
    item = {
        'id': original['id'],
        'label': original.get('label', ''),
        'requirement': original.get('text', ''),
        'published_text': original.get('text', ''),
        'quote': excerpt,
        'span': span,
        'notice_revision': _revision(original),
        'status': status,
    }
    if status in STATUS_LABELS:
        item['status_label'] = STATUS_LABELS[status]
    item.update(details)
    return item


def _line(item):
    if item['status'] == CONFIRMED:
        return '{}（当期公开原文，修订号 {}）：{}'.format(
            item['label'], item['notice_revision'], item['quote'])
    if item['status'] == PENDING:
        return '待复核：{}（缺少当期公开依据：{}）'.format(
            item['label'], '、'.join(item.get('missing_public_basis', ())))
    return '待澄清：{}（考生须补充：{}）'.format(
        item['label'], '、'.join(item.get('clarify', ())))


def statement(request, view):
    """Build a transferable, public-only supplement statement."""
    originals = {row['id']: row for row in view.records if row['kind'] == 'notice'}
    candidates, _ = retrieve(request=request, view=view, groups=PUBLIC_GROUPS)
    grouped = {CONFIRMED: [], PENDING: [], CLARIFY: []}
    for candidate in candidates:
        original = originals.get(candidate.identity)
        if original is None:
            continue
        status, details = assess(original, request)
        if status == EXCLUDED:
            continue
        span = candidate.row.get('attributes', {}).get('span')
        grouped[status].append(_entry(original, candidate.row.get('text', ''), span, status, details))
    requirements = grouped[CONFIRMED] + grouped[PENDING] + grouped[CLARIFY]
    return {
        'audience': 'candidate',
        'center': request.scope,
        'as_of': request.at.isoformat(),
        'generation': view.generation,
        'requirements': requirements,
        'confirmed_count': len(grouped[CONFIRMED]),
        'pending_count': len(grouped[PENDING]),
        'clarify_count': len(grouped[CLARIFY]),
        'clarify_fields': sorted({field for item in grouped[CLARIFY] for field in item.get('clarify', ())}),
        'lines': [_line(item) for item in requirements],
    }
