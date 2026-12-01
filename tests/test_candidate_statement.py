from copy import deepcopy
from dataclasses import replace

import pytest

from examdesk.candidate_dialogue.contracts import InputProblem
from examdesk.desk import Desk
from examdesk.evidence_snippets.contracts import Principal


def _opening():
    return {
        'publication': 'statement-opening',
        'expected_cursor': 0,
        'changes': [
            {
                'id': 'public-full',
                'kind': 'notice',
                'op': 'put',
                'body': {
                    'label': '普通考生补交通知',
                    'text': '普通考生可补交原件核验单\n报到凭条须保留至考试结束',
                    'scope': 'beacon-campus',
                    'terms': ['补交'],
                    'attributes': {
                        'exam_type': 'building-tech',
                        'candidate_tracks': ['ordinary', 'enterprise-sponsored'],
                        'phase': 'supplement',
                        'submission_deadline': '2030-06-05T15:45:00Z',
                        'notice_revision': 7,
                    },
                },
            },
            {
                'id': 'public-bare',
                'kind': 'notice',
                'op': 'put',
                'body': {
                    'label': '补充材料目录（仅列材料名）',
                    'text': '补交：学历认证报告',
                    'scope': 'beacon-campus',
                    'terms': ['补交'],
                    'attributes': {},
                },
            },
            {
                'id': 'handbook-only',
                'kind': 'notice',
                'op': 'put',
                'body': {
                    'label': '内部手册：补交适用条件',
                    'text': '普通考生补交须同时提交单位介绍信',
                    'scope': 'beacon-campus',
                    'terms': ['补交'],
                    'groups': ['notice-desk'],
                    'attributes': {
                        'exam_type': 'building-tech',
                        'candidate_tracks': ['ordinary'],
                        'phase': 'supplement',
                        'submission_deadline': '2030-06-05T15:45:00Z',
                        'notice_revision': 7,
                    },
                },
            },
        ],
    }


def _payload():
    return {
        'text': '补交',
        'subject': 'preview-operator',
        'center': 'beacon-campus',
        'at': '2030-06-05T14:00:00Z',
        'facts': {'exam_type': 'building-tech', 'candidate_track': 'ordinary', 'phase': 'supplement'},
        'request_id': 'statement-1',
        'conversation': 'statement-thread',
    }


@pytest.fixture
def live(tmp_path):
    desk = Desk(tmp_path / 'statement.sqlite')
    desk.publish(_opening())
    return desk


@pytest.fixture
def duty():
    return Principal('preview-operator', frozenset(('notice-desk',)), True)


def test_statement_excludes_handbook_even_for_privileged_operator(live, duty):
    result = live.query(_payload(), duty)
    statement = result['candidate_statement']
    rendered = str(statement)
    assert 'handbook-only' not in rendered
    assert '内部手册' not in rendered
    assert '单位介绍信' not in rendered


def test_confirmed_entries_carry_public_text_and_revision(live, duty):
    statement = live.query(_payload(), duty)['candidate_statement']
    confirmed = [row for row in statement['requirements'] if row['status'] == 'confirmed']
    assert [row['id'] for row in confirmed] == ['public-full']
    lead = confirmed[0]
    assert lead['notice_revision'] == 7
    assert lead['quote'] == '普通考生可补交原件核验单'
    assert '修订号 7' in statement['lines'][0]


def test_pending_entry_does_not_suppress_confirmed_entry(live, duty):
    statement = live.query(_payload(), duty)['candidate_statement']
    statuses = {row['id']: row['status'] for row in statement['requirements']}
    assert statuses.get('public-full') == 'confirmed'
    assert statuses.get('public-bare') == 'pending'
    pending = next(row for row in statement['requirements'] if row['id'] == 'public-bare')
    assert pending['status_label'] == '待复核'
    assert 'candidate_tracks' in pending['missing_public_basis']
    assert 'exam_type' in pending['missing_public_basis']
    assert statement['confirmed_count'] == 1
    assert statement['pending_count'] == 1


def test_statement_available_when_internal_action_refers_out(live, duty):
    payload = dict(_payload(), request_id='statement-2')
    payload['facts'] = {'exam_type': 'building-tech', 'candidate_track': 'ordinary', 'phase': 'initial'}
    result = live.query(payload, duty)
    assert result['action'] == 'refer-to-exam-office'
    # The public statement is still produced from public records alone.
    assert result['candidate_statement']['audience'] == 'candidate'


def test_statement_appears_for_replayed_receipt(live, duty):
    first = live.query(_payload(), duty)
    again = live.query(deepcopy(_payload()), duty)
    assert again == first
    assert again['candidate_statement'] == first['candidate_statement']


def test_authorization_change_invalidates_receipt_and_context(live, duty):
    original = live.query(_payload(), duty)
    ticket = original['receipt']
    changed = replace(duty, groups=frozenset(('notice-desk', 'supervisor')))
    with pytest.raises(InputProblem, match='unknown_or_invalidated_receipt'):
        live.receipt(ticket, 'beacon-campus', changed)
    followup = dict(_payload(), text='what about next', request_id='statement-3')
    after = live.query(followup, changed)
    assert after['retrieval']['context_used'] is False
    assert after['authorization_epoch'] != original['authorization_epoch']


def test_restoring_authorization_cannot_revive_old_receipt(live, duty):
    original = live.query(_payload(), duty)
    changed = replace(duty, groups=frozenset(('notice-desk', 'supervisor')))
    live.query(dict(_payload(), request_id='statement-4'), changed)
    restored = live.query(dict(_payload(), request_id='statement-5'), duty)
    assert restored['authorization_epoch'] > original['authorization_epoch']
    with pytest.raises(InputProblem, match='unknown_or_invalidated_receipt'):
        live.receipt(original['receipt'], 'beacon-campus', duty)
    assert restored['receipt'] != original['receipt']
