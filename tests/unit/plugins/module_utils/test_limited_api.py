# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)
from __future__ import absolute_import, division, print_function
__metaclass__ = type

import io
import json

import pytest

from ansible.module_utils.six.moves.urllib.error import HTTPError

from ansible_collections.cubepathinc.cloud.plugins.module_utils import cubepath_api


class _Module(object):
    params = {'api_token': 't', 'api_url': 'https://api.example.test'}

    def fail_json(self, **kwargs):
        raise AssertionError(kwargs['msg'])


class _Response(object):
    def __init__(self, headers, body=b'{}'):
        self.headers = headers
        self._body = body

    def getcode(self):
        return 200

    def read(self):
        return self._body


def _error(status, headers):
    return HTTPError('https://api.example.test/x', status, 'err', headers, io.BytesIO(json.dumps({'detail': 'nope'}).encode()))


def _api(monkeypatch, outcome):
    def open_url(url, **kwargs):
        if isinstance(outcome, Exception):
            raise outcome
        return outcome
    monkeypatch.setattr(cubepath_api, 'open_url', open_url)
    return cubepath_api.CubePathAPI(_Module())


def test_not_limited_by_default(monkeypatch):
    api = _api(monkeypatch, _Response({}))
    api.get('/projects/')
    assert api.limited is False


def test_limited_is_set_by_the_header_of_a_success(monkeypatch):
    api = _api(monkeypatch, _Response({'X-CubePath-Limited': 'projects'}))
    api.get('/projects/')
    assert api.limited is True


@pytest.mark.parametrize('status,words', [(404, 'also means the resource is outside'), (403, 'routes of the organization')])
def test_403_and_404_get_a_hint_when_limited(monkeypatch, status, words):
    api = _api(monkeypatch, _error(status, {'X-CubePath-Limited': 'projects'}))
    with pytest.raises(AssertionError) as caught:
        api.get('/vps/1')
    assert 'nope' in str(caught.value)
    assert words in str(caught.value)
    assert api.limited is True


def test_no_hint_without_the_header(monkeypatch):
    api = _api(monkeypatch, _error(404, {}))
    with pytest.raises(AssertionError) as caught:
        api.get('/vps/1')
    assert 'limited' not in str(caught.value)


def test_no_hint_for_other_statuses(monkeypatch):
    api = _api(monkeypatch, _error(400, {'X-CubePath-Limited': 'projects'}))
    with pytest.raises(AssertionError) as caught:
        api.get('/vps/1')
    assert 'limited' not in str(caught.value)
