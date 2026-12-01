"""Duty authorization rule epochs.

Authorization changes are recorded as monotonically increasing epochs.  Every
receipt and every conversation turn stores the epoch it was issued under.  When
a subject's authorization rule is updated the epoch advances, so older receipts
and follow-up context can never be replayed — not even after the original rule
is restored, because the epoch only ever moves forward.
"""

from ..candidate_dialogue.contracts import key
from ..notice_editions.contracts import fingerprint


DDL = """
CREATE TABLE IF NOT EXISTS duty_authorization (
    scope TEXT NOT NULL, subject TEXT NOT NULL, audience TEXT NOT NULL,
    epoch INTEGER NOT NULL, updated TEXT NOT NULL,
    PRIMARY KEY(scope, subject)
);
CREATE TABLE IF NOT EXISTS duty_authorization_log (
    serial INTEGER PRIMARY KEY AUTOINCREMENT, scope TEXT NOT NULL, subject TEXT NOT NULL,
    audience TEXT NOT NULL, epoch INTEGER NOT NULL, updated TEXT NOT NULL
);
"""


def setup(con):
    con.executescript(DDL)


def audience_of(groups):
    return fingerprint(sorted(groups))


def _row(con, scope, subject):
    return con.execute(
        'SELECT epoch, audience FROM duty_authorization WHERE scope=? AND subject=?',
        (scope, subject)).fetchone()


def observe(con, scope, subject, groups, moment):
    """Record the authorization presented for ``subject`` and return its epoch.

    The first sighting seeds epoch 1.  Repeated sightings under the same
    audience keep that epoch.  Any change to the audience advances the epoch,
    and a restored earlier rule receives a still higher epoch, so receipts that
    predate the change stay dead even after the original rule comes back.
    """
    key(scope, 'center')
    key(subject, 'subject')
    audience = audience_of(groups)
    row = _row(con, scope, subject)
    if row is None:
        epoch = 1
        con.execute('INSERT INTO duty_authorization VALUES (?,?,?,?,?)',
                    (scope, subject, audience, epoch, moment.isoformat()))
        con.execute('INSERT INTO duty_authorization_log (scope, subject, audience, epoch, updated) '
                    'VALUES (?,?,?,?,?)', (scope, subject, audience, epoch, moment.isoformat()))
        return epoch
    if row['audience'] == audience:
        return row['epoch']
    epoch = row['epoch'] + 1
    con.execute('UPDATE duty_authorization SET audience=?, epoch=?, updated=? '
                'WHERE scope=? AND subject=?', (audience, epoch, moment.isoformat(), scope, subject))
    con.execute('INSERT INTO duty_authorization_log (scope, subject, audience, epoch, updated) '
                'VALUES (?,?,?,?,?)', (scope, subject, audience, epoch, moment.isoformat()))
    return epoch


def current(con, scope, subject, groups):
    """Live epoch for ``groups`` without recording anything.

    ``0`` means the subject has never acted under this scope; ``None`` means the
    presented audience is not the one currently authorized.  Callers must treat
    ``None`` as invalidated.
    """
    row = _row(con, scope, subject)
    if row is None:
        return 0
    if row['audience'] != audience_of(groups):
        return None
    return row['epoch']
