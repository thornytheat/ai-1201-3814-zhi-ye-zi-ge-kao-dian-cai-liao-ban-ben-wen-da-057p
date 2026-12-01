import json
from datetime import datetime, timezone
from pathlib import Path
from .settings import REQUEST_FIELDS
from .candidate_dialogue.contracts import InputProblem, key
from .candidate_dialogue.service import classified_intent, parse, with_context
from .notice_editions.service import Editions
from .materials_retrieval.service import recall_channel_receipt, retrieve
from .invigilator_scope.service import duty_review, evaluate
from .evidence_snippets.contracts import Principal
from .evidence_snippets.service import approval_deadline, choose, decision_envelope, review_offer, verify_handover
from .candidate_statement.service import statement as candidate_statement
from .duty_access import service as duty_access
from .exam_support_book import service as journal


class Desk:
    def __init__(self, db):
        self.editions = Editions(db, journal.setup)

    def publish(self, payload):
        if not isinstance(payload, dict):
            raise InputProblem('expected_object', 'publication')
        if set(payload) - {'publication', 'expected_cursor', 'changes'}:
            raise InputProblem('unexpected_publication_field', 'publication')
        return self.editions.publish(payload)

    def status(self):
        with self.editions.connection() as con:
            return self.editions.status(con)

    def history(self):
        with self.editions.connection() as con:
            return self.editions.history(con)

    def rollback(self, generation, cursor):
        return self.editions.rollback(generation, cursor)

    def query(self, payload, principal):
        request = parse(payload, REQUEST_FIELDS)
        if request.subject != principal.subject:
            raise InputProblem('subject_mismatch', 'subject')
        if 'at' in payload and not principal.operator:
            raise InputProblem('clock_override_requires_operator', 'at')
        with self.editions.connection(write=True) as con:
            view = self.editions.view(con, request.at, request.scope)
            epoch = duty_access.observe(con, request.scope, principal.subject, principal.groups, request.at)
            identity, prior = journal.check_replay(con, request, principal, view, payload, epoch)
            if prior is not None:
                return prior
            context, mode = journal.context_from(con, request, principal, view, epoch)
            followup = request.text.casefold().startswith(('what about', 'and ', '那', '还有'))
            inherited = context if followup else None
            if inherited:
                request = with_context(request, inherited)
            candidates, metadata = retrieve(request=request, view=view, groups=principal.groups)
            metadata['thread'] = mode if followup else 'new_topic'
            metadata['context_used'] = inherited is not None
            metadata['intent'] = classified_intent(request)
            metadata['source_tally'] = recall_channel_receipt(candidates, view)
            findings = evaluate(candidates, view, request, principal.groups)
            metadata['intake_review'] = duty_review(findings, request)
            chosen = choose(findings, request, metadata, {})
            decision = decision_envelope(chosen, request, view, metadata)
            decision['handover'] = review_offer(chosen, request)
            decision['handover_check'] = verify_handover(decision)
            decision['decision_window'] = approval_deadline(decision)
            decision['candidate_statement'] = candidate_statement(request, view)
            decision['authorization_epoch'] = epoch
            journal.save_context(con, request, principal, view, decision, inherited, epoch)
            return journal.file_receipt(con, decision, request, principal, view, payload, identity, epoch)

    def receipt(self, ticket, scope, principal, *, clock=None):
        key(scope, 'center')
        key(ticket, 'receipt')
        with self.editions.connection() as con:
            moment = clock or datetime.now(timezone.utc)
            view = self.editions.view(con, moment, scope)
            epoch = duty_access.current(con, scope, principal.subject, principal.groups)
            saved = journal.open_receipt(con, ticket, principal, view, epoch)
            if saved is None or saved['center'] != scope or journal.potential_expiry(saved, moment):
                raise InputProblem('unknown_or_invalidated_receipt', 'receipt')
            return saved

    def activity(self, scope, principal):
        key(scope, 'center')
        with self.editions.connection() as con:
            view = self.editions.view(con, datetime.now(timezone.utc), scope)
            epoch = duty_access.current(con, scope, principal.subject, principal.groups)
            return journal.summarize(con, principal, scope, view, epoch)

    def seed(self, data_dir):
        source = Path(data_dir) / 'notice-opening.json'
        with source.open(encoding='utf-8') as stream:
            return self.publish(json.load(stream))

    def handover(self, ticket, scope, payload, principal, *, clock=None):
        key(scope, 'center')
        key(ticket, 'receipt')
        if not principal.operator and principal.subject == 'public':
            raise InputProblem('authenticated_handover_required', 'subject')
        if not isinstance(payload, dict) or set(payload) != {'choice'}:
            raise InputProblem('expected_handover_choice', 'choice')
        moment = clock or datetime.now(timezone.utc)
        with self.editions.connection(write=True) as con:
            view = self.editions.view(con, moment, scope)
            epoch = duty_access.current(con, scope, principal.subject, principal.groups)
            return journal.register_handover(con, ticket, payload['choice'], scope, view, principal, moment, epoch)



def demonstration(data_dir, db):
    root = Path(data_dir)
    desk = Desk(db)
    def file(name):
        return json.loads((root / name).read_text(encoding='utf-8'))
    published = desk.seed(root)
    request = file('first-notice-request.json')
    identity = Principal(request['subject'], frozenset(('notice-desk',)), True)
    baseline = desk.query(request, identity)
    incident = desk.publish(file('notice-change-notice.json'))
    later = desk.query(request, identity)
    outcome = desk.rollback(published['generation'], incident['cursor'])
    restored = desk.query(request, identity)
    return {'opening': published, 'normal': baseline, 'incident': incident,'degraded': later,
            'switch': outcome, 'after_switch': restored}
