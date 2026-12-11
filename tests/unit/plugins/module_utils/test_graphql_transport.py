# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)
from __future__ import absolute_import, division, print_function
__metaclass__ = type

import json
import os
import re
from unittest import mock

import pytest

from ansible_collections.cubepathinc.cloud.plugins.module_utils import cubepath_api


GALAXY_YML = os.path.join(os.path.dirname(__file__), '..', '..', '..', '..', 'galaxy.yml')


def _version():
    with open(GALAXY_YML) as f:
        return re.search(r'^version:\s*([0-9][^\s#]*)\s*$', f.read(), re.M).group(1)


class Failed(Exception):
    pass


class _Module(object):
    params = {'api_token': 'tok', 'api_url': 'https://api.example.test/'}

    def fail_json(self, **kwargs):
        raise Failed(kwargs)


class _Response(object):
    def __init__(self, body, status=200):
        self.body = json.dumps(body).encode()
        self.status = status

    def getcode(self):
        return self.status

    def read(self):
        return self.body


@pytest.fixture
def sent(monkeypatch):
    """Replaces the HTTP call: `answers` are served in order, every request is recorded."""
    class Calls(list):
        pass

    calls = Calls()
    answers = []

    def open_url(url, method=None, headers=None, data=None, timeout=None, validate_certs=None):
        calls.append({'url': url, 'method': method, 'headers': headers, 'data': json.loads(data) if data else None})
        answer = answers.pop(0) if len(answers) > 1 else answers[0]
        if isinstance(answer, Exception):
            raise answer
        return _Response(answer)

    monkeypatch.setattr(cubepath_api, 'open_url', open_url)
    monkeypatch.setattr(cubepath_api.time, 'sleep', lambda s: calls.append({'sleep': s}))
    calls.answers = answers
    return calls


def _api():
    return cubepath_api.CubePathAPI(_Module())


def _error(code, message='boom', **extensions):
    return {'errors': [{'message': message, 'extensions': dict(code=code, **extensions)}], 'data': None}


def test_every_request_carries_the_client_header_and_the_user_agent(sent):
    sent.answers.append({'data': {'x': 1}})
    api = _api()
    assert api.graphql('query { x }') == {'x': 1}
    api.get('/projects/')
    for call in [c for c in sent if 'url' in c]:
        assert call['headers']['X-CubePath-Client'] == 'cubepath-ansible/%s' % _version()
        assert call['headers']['User-Agent'] == 'CubePathAnsible/%s' % _version()
        assert call['headers']['Authorization'] == 'Bearer tok'


def test_graphql_is_one_post_of_graphql_with_the_token(sent):
    sent.answers.append({'data': {'x': 1}})
    _api().graphql('query($a: Int) { x(a: $a) }', {'a': 1})
    requests = [c for c in sent if 'url' in c]
    assert len(requests) == 1
    assert requests[0]['method'] == 'POST'
    assert requests[0]['url'] == 'https://api.example.test/graphql'
    assert requests[0]['data'] == {'query': 'query($a: Int) { x(a: $a) }', 'variables': {'a': 1}}


@pytest.mark.parametrize('code, status', [
    ('UNAUTHENTICATED', 401), ('FORBIDDEN', 403), ('NOT_FOUND', 404), ('BAD_USER_INPUT', 400),
    ('QUERY_TOO_COMPLEX', 400), ('INTERNAL_ERROR', 500),
])
def test_error_codes_end_the_module_with_the_server_message(sent, code, status):
    sent.answers.append(_error(code, 'zone not found', reason='zone_not_found'))
    with pytest.raises(Failed) as error:
        _api().graphql('query { x }')
    failure = error.value.args[0]
    assert failure['msg'] == 'API request failed: POST https://api.example.test/graphql - zone not found (zone_not_found)'
    assert (failure['error_code'], failure['error_reason'], failure['status']) == (code, 'zone_not_found', status)
    # one request: an error is never retried on REST nor answered with a partial result
    assert len([c for c in sent if 'url' in c]) == 1


def test_rate_limited_waits_the_time_the_server_asks_and_retries(sent):
    sent.answers.extend([_error('RATE_LIMITED', reason='budget', retryAfterMs=1500), {'data': {'x': 1}}])
    assert _api().graphql('query { x }') == {'x': 1}
    assert {'sleep': 1.5} in sent


def test_rate_limited_for_too_long_is_reported(sent):
    sent.answers.append(_error('RATE_LIMITED', 'slow down', reason='budget', retryAfterMs=60000))
    with pytest.raises(Failed) as error:
        _api().graphql('query { x }')
    assert error.value.args[0]['status'] == 429
    assert not [c for c in sent if 'sleep' in c]


def test_unavailable_metrics_are_retried_twice_like_a_503(sent):
    sent.answers.append(_error('METRICS_UNAVAILABLE', 'try later', reason='unavailable'))
    with pytest.raises(Failed) as error:
        _api().graphql('query { x }')
    assert error.value.args[0]['status'] == 503
    assert len([c for c in sent if 'url' in c]) == 3


def test_an_answer_with_errors_and_data_is_a_failure(sent):
    sent.answers.append({'data': {'x': 1}, 'errors': [{'message': 'partial', 'extensions': {'code': 'INTERNAL_ERROR'}}]})
    with pytest.raises(Failed):
        _api().graphql('query { x }')


def test_an_answer_without_data_is_a_failure(sent):
    sent.answers.append({})
    with pytest.raises(Failed) as error:
        _api().graphql('query { x }')
    assert 'no data' in error.value.args[0]['msg']
