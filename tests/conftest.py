from copy import deepcopy
import json
from pathlib import Path

import pytest

from examdesk.desk import Desk
from examdesk.evidence_snippets.contracts import Principal
from examdesk.candidate_dialogue.service import parse
from examdesk.settings import REQUEST_FIELDS


DATA = Path(__file__).resolve().parents[1] / 'sample_data'


@pytest.fixture
def opening():
    return json.loads((DATA / 'notice-opening.json').read_text(encoding='utf-8'))


@pytest.fixture
def incident():
    return json.loads((DATA / 'notice-change-notice.json').read_text(encoding='utf-8'))


@pytest.fixture
def payload():
    return json.loads((DATA / 'first-notice-request.json').read_text(encoding='utf-8'))


@pytest.fixture
def principal():
    return Principal('preview-operator', frozenset(('notice-desk',)), True)


@pytest.fixture
def desk(tmp_path, opening):
    live = Desk(tmp_path / 'desk.sqlite')
    initial = live.publish(deepcopy(opening))
    assert initial['generation'] == 1
    return live


@pytest.fixture
def request_args(payload):
    return parse(payload, REQUEST_FIELDS)


@pytest.fixture
def snapshot(desk, request_args):
    with desk.editions.connection() as con:
        return desk.editions.view(con, request_args.at, request_args.scope)
