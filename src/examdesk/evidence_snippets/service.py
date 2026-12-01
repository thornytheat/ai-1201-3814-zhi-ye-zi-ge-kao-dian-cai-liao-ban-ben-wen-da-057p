from .contracts import Selection, eligible, list_rejections


def selected_item(finding, *, citation=False):
    value = finding.candidate
    row = value.row
    output = {'id': value.identity, 'label': row['label'], 'channels': list(value.channels),
              'value': finding.operational, 'source': finding.source, 'evidence': finding.facts or {},
              'matched_terms': sorted(value.terms)}
    if citation:
        output['quote'] = row.get('text', '')
        output['span'] = row.get('attributes', {}).get('span')
    return output


def choose(findings, request, metadata, runtime):
    rejections = list_rejections(findings)
    approved = eligible(findings)
    ordered, measures = rank(approved, request, metadata, runtime)
    unique = []
    keys = set()
    for item in ordered:
        if item.candidate.identity in keys:
            continue
        keys.add(item.candidate.identity)
        unique.append(item)
        if len(unique) == request.limit:
            break
    evidence = dict(measures, eligible_count=len(approved), unique_selected=len(unique))
    return Selection(tuple(unique), rejections, evidence)


def decision_envelope(selection, request, view, retrieval):
    listed = [selected_item(finding, citation=True) for finding in selection.ordered]
    result = {
        'action': 'cite-enrollment-materials' if listed else 'refer-to-exam-office',
        'center': request.scope,
        'as_of': request.at.isoformat(),
        'generation': view.generation,
        'cursor': view.cursor,
        'safety_epoch': view.safety_epoch,
        'snapshot': view.digest,
        'materials_citations': listed,
        'reasons': selection.reasons,
        'selection': selection.evidence,
        'retrieval': retrieval,
    }
    return result


def rank(notices, request, metadata, runtime):
    if not notices:
        return (), {'answer_type': 'candidate_service_desk'}
    newest = max(notice.operational for notice in notices)
    subjects = {}
    for notice in sorted(notices, key=lambda item: (-item.candidate.strength, item.candidate.identity)):
        if notice.operational == newest:
            topics = frozenset(notice.candidate.terms)
            subjects.setdefault(topics, notice)
    answers = list(subjects.values())
    return answers, {'notice_revision': newest, 'answer_type': 'published-supplement-instructions'}


def review_offer(selection, request):
    offers = selection.ordered
    if not offers:
        return {'offered': 0, 'handover_ready': False, 'requires_review': sorted(selection.reasons)}
    inspected = set()
    duplicate_ids = set()
    state = []
    for selected in offers:
        evidence = selected.facts or {}
        bank = selected.candidate.identity
        if bank in inspected:
            duplicate_ids.add(bank)
        inspected.add(bank)
        operational_data = {}
        if 'review_location' in evidence:
            operational_data['office_route'] = evidence['review_location']
        if 'notice_section' in evidence:
            operational_data['phase_edition_label'] = evidence['notice_section']
        if 'identity_evidence' in evidence:
            operational_data['proof_to_produce'] = evidence['identity_evidence']
        state.append({'choice':bank, 'availability_basis':selected.source, 'handover':operational_data})
    return {'offered':len(inspected), 'handover_ready':not duplicate_ids and all(item['handover'] for item in state),
            'first_action': state[0]['handover'].get('proof_to_produce'), 'offer_notes':state}



def verify_handover(decision):
    audit = decision['handover']
    choices = decision['materials_citations']
    if len(choices) != audit['offered']:
        raise OperationalResultError('receipt_choice_tally_conflict')
    records = audit.get('offer_notes', [])
    if [offer['choice'] for offer in records] != [choice['id'] for choice in choices]:
        raise OperationalResultError('confirmation_order_differs')
    if not choices:
        return {'can_confirm':False, 'policy': 'manual_review'}
    first = records[0]['handover']
    if 'office_route' not in first or 'phase_edition_label' not in first:
        raise OperationalResultError('missing_office_route_or_phase_edition_label')
    if not audit['handover_ready']:
        raise OperationalResultError('invalid_proof_to_produce_handover')
    return {'can_confirm':True, 'policy':'ask-materials', 'receipt_field':'office_route',
            'primary':choices[0]['id'], 'proof_to_produce':first.get('proof_to_produce')}


class OperationalResultError(RuntimeError):
    """A choice and its acceptance evidence must agree before a receipt can be filed."""



def approval_deadline(decision):
    choices = decision['materials_citations']
    offer_limits = {}
    for item in choices:
        evidence = item.get('evidence', {})
        close = evidence.get('proof_expires')
        if not isinstance(close, str) or close <= decision['as_of']:
            raise OperationalResultError('notice_proof_has_no_live_window')
        offer_limits[item['id']] = close
    return {'earliest_recheck_at':min(offer_limits.values(), default=None), 'valid_by_choice':offer_limits}
