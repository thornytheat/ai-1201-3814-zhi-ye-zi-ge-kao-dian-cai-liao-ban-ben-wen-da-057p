import json
import sqlite3
from secrets import token_hex
from .contracts import audience_signature, input_signature, same_edition, same_principal, ticket_id
from ..candidate_dialogue.contracts import InputProblem
from ..notice_editions.contracts import ShiftConflict, serialize
from ..duty_access import service as duty_access


LOG_DDL = """
CREATE TABLE IF NOT EXISTS notice_receipts (
    ticket TEXT PRIMARY KEY, subject TEXT NOT NULL, scope TEXT NOT NULL,
    audience TEXT NOT NULL, generation INTEGER NOT NULL, cursor INTEGER NOT NULL,
    safety_epoch INTEGER NOT NULL, auth_epoch INTEGER NOT NULL DEFAULT 0,
    request_hash TEXT NOT NULL, created TEXT NOT NULL,
    result TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS notice_subject_receipts ON notice_receipts(scope, subject, cursor, created);
"""

MIGRATION_DDL = """
ALTER TABLE notice_receipts ADD COLUMN auth_epoch INTEGER NOT NULL DEFAULT 0;
ALTER TABLE notice_threads ADD COLUMN auth_epoch INTEGER NOT NULL DEFAULT 0;
"""


def _migrate(con):
    for statement in MIGRATION_DDL.strip().splitlines():
        try:
            con.execute(statement)
        except sqlite3.OperationalError:
            # Column already present on databases created with the current DDL.
            pass



def setup(con):
    con.executescript(LOG_DDL)
    con.executescript(OPERATIONS_DDL)
    con.executescript(FOLLOWUP_DDL)
    con.executescript(THREAD_DDL)
    _migrate(con)
    duty_access.setup(con)


def look_up(con, ticket):
    return con.execute('SELECT * FROM notice_receipts WHERE ticket=?', (ticket,)).fetchone()


def check_replay(con, request, principal, view, payload, epoch):
    identity = ticket_id(request, principal, view) if request.request_id is not None else token_hex(14)
    existing = look_up(con, identity)
    if existing is None:
        return identity, None
    if not same_principal(existing, principal, audience_signature(principal.groups)) or not same_edition(existing, view):
        raise ShiftConflict('receipt_identity_conflict', head=view.cursor)
    if existing['auth_epoch'] != epoch:
        raise ShiftConflict('receipt_identity_conflict', head=view.cursor)
    if existing['request_hash'] != input_signature(payload):
        raise ShiftConflict('request_id_reused', head=view.cursor)
    recorded = json.loads(existing['result'])
    if safety_changed(recorded, view) or potential_expiry(recorded, request.at):
        raise ShiftConflict('request_receipt_expired', head=view.cursor)
    return identity, recorded


def file_receipt(con, evidence, request, principal, view, payload, ticket, epoch):
    result = dict(evidence, receipt=ticket)
    con.execute('INSERT INTO notice_receipts '
                '(ticket, subject, scope, audience, generation, cursor, safety_epoch, auth_epoch, '
                'request_hash, created, result) VALUES (?,?,?,?,?,?,?,?,?,?,?)',
                (ticket, principal.subject, request.scope, audience_signature(principal.groups),
                 view.generation, view.cursor, view.safety_epoch, epoch, input_signature(payload),
                 request.at.isoformat(), serialize(result)))
    store_duty_projection(con, ticket, result)
    return result


def open_receipt(con, ticket, principal, view, epoch):
    stored = look_up(con, ticket)
    if (stored is not None and same_principal(stored, principal, audience_signature(principal.groups))
            and same_edition(stored, view) and stored['auth_epoch'] == epoch):
        saved = json.loads(stored['result'])
        if not safety_changed(saved, view):
            return saved
    return None


def summarize(con, principal, scope, view, epoch):
    counters = {}
    if epoch is None:
        return {'counts': {}, 'cursor': view.cursor, 'generation': view.generation,
                'duty_readings': duty_readings(con, scope, principal, view.cursor, None),
                'recent_handovers': handover_history(con, principal, scope, view.cursor, None)}
    for row in con.execute('SELECT result FROM notice_receipts WHERE scope=? AND subject=? AND '
                           'audience=? AND cursor=? AND auth_epoch=? LIMIT 500',
                           (scope, principal.subject, audience_signature(principal.groups), view.cursor, epoch)):
        action = json.loads(row['result'])['action']
        counters[action] = counters.get(action, 0) + 1
    return {'counts': counters, 'cursor': view.cursor, 'generation': view.generation,
            'duty_readings': duty_readings(con, scope, principal, view.cursor, epoch),
            'recent_handovers': handover_history(con, principal, scope, view.cursor, epoch)}


THREAD_DDL = """
CREATE TABLE IF NOT EXISTS notice_threads (
    scope TEXT NOT NULL, subject TEXT NOT NULL, conversation TEXT NOT NULL,
    audience TEXT NOT NULL, generation INTEGER NOT NULL, cursor INTEGER NOT NULL,
    safety_epoch INTEGER NOT NULL, auth_epoch INTEGER NOT NULL DEFAULT 0,
    query TEXT NOT NULL, last_seen TEXT NOT NULL,
    PRIMARY KEY(scope, subject, conversation)
);
"""


def context_from(con, request, principal, view, epoch):
    if not request.conversation:
        return None, 'standalone'
    row = con.execute('SELECT * FROM notice_threads WHERE scope=? AND subject=? AND conversation=?',
                      (request.scope, principal.subject, request.conversation)).fetchone()
    if (row is None or not same_edition(row, view) or row['auth_epoch'] != epoch
            or not same_principal(row, principal, audience_signature(principal.groups))):
        return None, 'new_or_invalidated_thread'
    from ..candidate_dialogue.contracts import instant
    elapsed = (request.at - instant(row['last_seen'])).total_seconds()
    if not 0 <= elapsed < 1200:
        return None, 'expired_or_out_of_order_turn'
    return row['query'], 'within_turn_window'


def save_context(con, request, principal, view, result, inherited, epoch):
    if not request.conversation:
        return
    if not result['materials_citations']:
        con.execute('DELETE FROM notice_threads WHERE scope=? AND subject=? AND conversation=? AND last_seen<=?',
                    (request.scope, principal.subject, request.conversation, request.at.isoformat()))
        return
    query = request.text if inherited is None else inherited
    con.execute(
        'INSERT INTO notice_threads '
        '(scope, subject, conversation, audience, generation, cursor, safety_epoch, auth_epoch, '
        'query, last_seen) VALUES (?,?,?,?,?,?,?,?,?,?) '
        'ON CONFLICT(scope,subject,conversation) DO UPDATE SET audience=excluded.audience, '
        'generation=excluded.generation,cursor=excluded.cursor,safety_epoch=excluded.safety_epoch,'
        'auth_epoch=excluded.auth_epoch,query=excluded.query,last_seen=excluded.last_seen '
        'WHERE excluded.last_seen>=notice_threads.last_seen',
        (request.scope, principal.subject, request.conversation, audience_signature(principal.groups),
         view.generation, view.cursor, view.safety_epoch, epoch, query, request.at.isoformat()),
    )


OPERATIONS_DDL = """
CREATE TABLE IF NOT EXISTS notice_duty_projection (
    receipt TEXT NOT NULL REFERENCES notice_receipts(ticket) ON DELETE CASCADE,
    choice_id TEXT NOT NULL, choice_position INTEGER NOT NULL,
    label TEXT NOT NULL, source TEXT, operational_value REAL,
    supplement_window_end TEXT,
    enrollment_track TEXT,
    record_phase TEXT,
    PRIMARY KEY(receipt, choice_id)
);
"""


def operational_evidence(item):
    source = item['evidence']
    supplement_window_end = source.get('submission_deadline')
    enrollment_track = source.get('track')
    record_phase = source.get('phase')
    return (
        supplement_window_end,
        enrollment_track,
        record_phase,
    )


def store_duty_projection(con, ticket, outcome):
    for position, choice in enumerate(outcome['materials_citations'], start=1):
        detail = operational_evidence(choice)
        con.execute(
            'INSERT INTO notice_duty_projection VALUES (?,?,?,?,?,?,?,?,?)',
            (ticket, choice['id'], position, choice['label'], choice['source'], choice['value'], *detail),
        )


def duty_readings(con, scope, principal, cursor, epoch):
    query = """
        SELECT COUNT(*) AS offered_choices,
            MIN(supplement_window_end) AS first_supplement_window_end,
            MAX(supplement_window_end) AS last_supplement_window_end,
            COUNT(DISTINCT enrollment_track) AS distinct_enrollment_track,
            COUNT(DISTINCT record_phase) AS distinct_record_phase
        FROM notice_duty_projection offer
        JOIN notice_receipts review ON review.ticket=offer.receipt
        WHERE review.scope=? AND review.subject=? AND review.audience=? AND review.cursor=?
        """
    values = (scope, principal.subject, audience_signature(principal.groups), cursor)
    if epoch is None:
        query += ' AND 1=0'
    else:
        query += ' AND review.auth_epoch=?'
        values = (*values, epoch)
    return dict(con.execute(query, values).fetchone())


from ..candidate_dialogue.contracts import key


FOLLOWUP_DDL = """
CREATE TABLE IF NOT EXISTS notice_duty_acceptance (
    origin TEXT NOT NULL REFERENCES notice_receipts(ticket),
    notice_choice TEXT NOT NULL, operator_subject TEXT NOT NULL,
    checked_at TEXT NOT NULL, identity_evidence TEXT NOT NULL,
    PRIMARY KEY(origin, notice_choice)
);
CREATE INDEX IF NOT EXISTS notice_handover_clock ON notice_duty_acceptance(checked_at);
"""


def register_handover(con, receipt, choice, scope, view, principal, moment, epoch):
    key(choice, 'notice_choice')
    source = open_receipt(con, receipt, principal, view, epoch)
    if source is None or source['center'] != scope:
        raise InputProblem('unknown_or_invalidated_receipt', 'receipt')
    limit = source['decision_window']['valid_by_choice'].get(choice)
    if limit is not None and not source['as_of'] <= moment.isoformat() < limit:
        raise InputProblem('handover_outside_current_proof_window', 'choice')
    if choice in view.masked:
        raise ShiftConflict('notice_choice_on_operational_hold', head=view.cursor)
    candidates = [entry for entry in source['materials_citations'] if entry['id'] == choice]
    if len(candidates) != 1:
        raise InputProblem('not_on_notice_decision', 'choice')
    evidence = candidates[0]['evidence']
    if 'identity_evidence' not in evidence:
        raise InputProblem('missing_identity_evidence', 'evidence')
    marker = serialize(evidence['identity_evidence'])
    sql = ('INSERT OR IGNORE INTO notice_duty_acceptance '
           '(origin,notice_choice,operator_subject,checked_at,identity_evidence) VALUES (?,?,?,?,?)')
    status = con.execute(sql, (receipt, choice, principal.subject, moment.isoformat(), marker))
    recorded = con.execute('SELECT * FROM notice_duty_acceptance WHERE origin=? AND notice_choice=?',
                           (receipt, choice)).fetchone()
    return {'receipt': receipt, 'notice_choice': choice, 'action': 'acknowledge-materials', 'label': '补交材料现场核验',
             'first_checked_at': recorded['checked_at'], 'changed':status.rowcount == 1,
             'identity_evidence':json.loads(recorded['identity_evidence']), 'cursor':view.cursor}


def handover_history(con, principal, scope, cursor, epoch):
    query = """SELECT h.notice_choice, h.checked_at, h.identity_evidence
        FROM notice_duty_acceptance h JOIN notice_receipts r ON r.ticket=h.origin
        WHERE r.scope=? AND r.subject=? AND r.audience=? AND r.cursor=?"""
    values = [scope, principal.subject, audience_signature(principal.groups), cursor]
    if epoch is None:
        query += ' AND 1=0'
    else:
        query += ' AND r.auth_epoch=?'
        values.append(epoch)
    query += ' ORDER BY h.checked_at DESC, h.notice_choice LIMIT 40'
    rows = con.execute(query, tuple(values))
    return [dict(row) | {'identity_evidence':json.loads(row['identity_evidence'])} for row in rows]



def safety_changed(result, view):
    return any(choice['id'] in view.masked for choice in result.get('materials_citations', ()))


def potential_expiry(result, at):
    deadline = result.get('decision_window', {}).get('earliest_recheck_at')
    return deadline is not None and at.isoformat() >= deadline
