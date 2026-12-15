# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)
from __future__ import absolute_import, division, print_function
__metaclass__ = type

# The CDN metrics against the REST answers the API served in the live smoke of 2026-12-15
# (tests/fixtures/live/cdn-metrics-2026-12-15.json): absolute windows (`from`/`to` in the filters) of 12 hours and
# 14 days, buckets the cache read has no HIT or MISS for, and the routes that never had `period_minutes`.
# The REST answer is the expected output, key for key.

import json
import os

import pytest

from ansible_collections.cubepathinc.cloud.plugins.module_utils import cubepath_cdn_metrics

LIVE = os.path.join(os.path.dirname(__file__), '..', '..', '..', 'fixtures', 'live', 'cdn-metrics-2026-12-15.json')
ZONE = '3f0c9b1e-5a6d-4c7e-9f21-0a1b2c3d4e5f'
DOMAIN = 'www.shop.example'
# The routes that give the length of the window; the series (requests, bandwidth, cache) and file-extensions do not.
WITH_PERIOD = ('summary', 'status-codes', 'top-urls', 'top-countries', 'top-asn', 'top-user-agents', 'blocked', 'pops')

with open(LIVE) as f:
    CAPTURE = json.load(f)


class FakeAPI(object):
    def __init__(self, data):
        self.data = data
        self.calls = []

    def graphql(self, query, variables=None):
        self.calls.append((query, variables))
        return self.data


def fetch(metric, filters, data, minutes=None, now=None):
    """One metric read as cdn_zone_info does it, with the defaults of the smoke (metrics_minutes 60, its clock)."""
    api = FakeAPI(data)
    minutes = CAPTURE['metrics_minutes'] if minutes is None else minutes
    now = CAPTURE['now'] if now is None else now
    return cubepath_cdn_metrics.fetch(api, ZONE, DOMAIN, metric, minutes, filters, now=now), api


@pytest.mark.parametrize('read', CAPTURE['reads'], ids=lambda r: '%s-%s' % (r['read'], r['metric']))
def test_an_absolute_window_gives_the_rest_answer_of_the_live_api(read):
    out, api = fetch(read['metric'], read['filters'], read['graphql'])
    assert out == read['rest']
    # the window asked travels to GraphQL as Unix seconds, next to the minutes it takes precedence over
    variables = api.calls[0][1]
    assert variables['minutes'] == CAPTURE['metrics_minutes'] and variables['from'] < variables['to']


def as_served(data):
    """The GraphQL data as the server writes it: a whole Float is a JSON integer (28, 0), as Go encodes it."""
    def number(text):
        value = float(text)
        return int(value) if value.is_integer() else value
    return json.loads(json.dumps(data), parse_float=number)


def typed(value):
    """The value with the type of each number next to it, so that 0 and 0.0 differ."""
    if isinstance(value, dict):
        return dict((k, typed(v)) for k, v in value.items())
    if isinstance(value, list):
        return [typed(v) for v in value]
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return (type(value).__name__, value)
    return value


@pytest.mark.parametrize('read', CAPTURE['reads'], ids=lambda r: '%s-%s' % (r['read'], r['metric']))
def test_a_float_of_the_rest_answer_stays_a_float_when_graphql_writes_it_whole(read):
    # REST declared the rates, the series values and cache_hit_pct `float` (api/cdn/schemas.py): 0.0, 28.0, 1018.0
    out = fetch(read['metric'], read['filters'], as_served(read['graphql']))[0]
    assert typed(out) == typed(read['rest'])


def test_the_whole_values_of_both_series_and_of_the_comparison_are_floats_and_the_counters_stay_integers():
    for metric, field in (('requests', 'cdnRequests'), ('bandwidth', 'cdnBandwidth')):
        out = fetch(metric, {}, {field: [{'ts': 60, 'value': 2}, {'ts': 120, 'value': 0.5}]}, minutes=5, now=600)[0]
        assert typed([p['value'] for p in out['data']]) == [('float', 2.0), ('float', 0.5)]
    data = empty_summary(1797321600, 1797325200)
    data['cdnSummary']['previous'] = {'from': 1797318000, 'to': 1797321600, 'totalRequests': 99, 'totalBandwidth': 7,
                                      'cacheHitRate': 50, 'errorRate': 0}
    data['cdnSummary']['delta'] = {'totalRequestsPct': -100, 'totalBandwidthPct': -100, 'cacheHitRatePp': -50,
                                   'errorRatePp': None}
    out = fetch('summary', {'compare': 'previous_period'}, data)[0]
    assert typed(dict((k, out[k]) for k in ('total_requests', 'cache_hits', 'cache_hit_rate', 'error_5xx_rate'))) == {
        'total_requests': ('int', 0), 'cache_hits': ('int', 0), 'cache_hit_rate': ('float', 0.0),
        'error_5xx_rate': ('float', 0.0)}
    assert typed(out['previous']) == {
        'from': '2026-12-15T07:00:00Z', 'to': '2026-12-15T08:00:00Z', 'total_requests': ('int', 99),
        'total_bandwidth': ('int', 7), 'cache_hit_rate': ('float', 50.0), 'error_rate': ('float', 0.0)}
    # a change without a period before to compare with stays null
    assert typed(out['delta']) == {'total_requests_pct': ('float', -100.0), 'total_bandwidth_pct': ('float', -100.0),
                                   'cache_hit_rate_pp': ('float', -50.0), 'error_rate_pp': None}


@pytest.mark.parametrize('read', [r for r in CAPTURE['reads'] if r['metric'] in WITH_PERIOD],
                         ids=lambda r: '%s-%s' % (r['read'], r['metric']))
def test_period_minutes_is_the_length_of_the_absolute_window_not_metrics_minutes(read):
    out = fetch(read['metric'], read['filters'], read['graphql'])[0]
    days = read['filters']['from'][:10] != read['filters']['to'][:10]
    assert out['period_minutes'] == read['rest']['period_minutes'] == (20160 if days else 720)
    assert (out['from'], out['to']) == (read['filters']['from'], read['filters']['to'])


def test_cache_rows_that_are_neither_hit_nor_miss_make_no_bucket():
    reads = dict(((r['read'], r['metric']), r) for r in CAPTURE['reads'])
    # 2026-11-29: every row of the window has an empty cache status, at 3600 s (as captured) and at 60 s
    for key in (('t3c', 'cache'), ('t2', 'cache')):
        read = reads[key]
        assert read['graphql']['cdnCache'] and set(r['cacheStatus'] for r in read['graphql']['cdnCache']) == {''}
        out = fetch('cache', read['filters'], read['graphql'])[0]
        assert out['data'] == read['rest']['data'] == []
        assert out['hits'] == out['misses'] == out['hit_rate'] == out['byte_hit_rate'] == 0
    # a bucket that also has HIT or MISS rows keeps them, a `-` row adds nothing to it
    rows = [
        {'ts': 60, 'cacheStatus': 'HIT', 'requests': 3, 'bytes': 30},
        {'ts': 60, 'cacheStatus': '-', 'requests': 5, 'bytes': 50},
        {'ts': 120, 'cacheStatus': '-', 'requests': 7, 'bytes': 70},
        {'ts': 180, 'cacheStatus': 'MISS', 'requests': 1, 'bytes': 10},
    ]
    out = fetch('cache', {}, {'cdnCache': rows}, minutes=5, now=600)[0]
    assert out['data'] == [
        {'timestamp': '1970-01-01 00:01:00', 'hits': 3, 'misses': 0, 'hit_bytes': 30, 'miss_bytes': 0},
        {'timestamp': '1970-01-01 00:03:00', 'hits': 0, 'misses': 1, 'hit_bytes': 0, 'miss_bytes': 10},
    ]
    assert (out['hits'], out['misses'], out['hit_rate']) == (3, 1, 75.0)


@pytest.mark.parametrize('metric, filters, field', [
    ('requests', {}, 'cdnRequests'),
    ('bandwidth', {}, 'cdnBandwidth'),
    ('bandwidth', {'group_by': 'region'}, 'cdnBandwidthByRegion'),
    ('cache', {}, 'cdnCache'),
    ('file-extensions', {}, 'cdnFileExtensions'),
])
def test_the_series_have_no_period_minutes_with_any_window(metric, filters, field):
    for window in ({}, {'from': '2026-12-14T00:00:00Z', 'to': '2026-12-14T12:00:00Z'}):
        out = fetch(metric, dict(filters, **window), {field: []}, minutes=1440)[0]
        assert 'period_minutes' not in out


def empty_summary(start, end):
    data = dict((name, 0) for name in (
        'totalRequests', 'totalBandwidth', 'cacheHitRate', 'errorRate', 'cacheHits', 'cacheMisses', 'cacheHitBytes',
        'cacheMissBytes', 'cacheByteHitRate', 'error4xxRate', 'error5xxRate'))
    data.update({'from': start, 'to': end})
    return {'cdnSummary': data}


def test_the_breakdowns_keep_metrics_minutes_as_period_minutes_without_from():
    out = fetch('top-urls', {}, {'cdnTopUrls': []}, minutes=1440)[0]
    assert out['period_minutes'] == 1440
    # the last 1440 minutes read at 09:18:30 end at 09:18:00 (30 seconds ago): 1439.5 minutes, still 1440
    out = fetch('summary', {}, empty_summary(1797239910, 1797326280), minutes=1440)[0]
    assert out['period_minutes'] == 1440


def test_an_absolute_window_ends_30_seconds_ago_at_the_latest_and_its_minutes_are_rounded_up():
    # from 08:00:00 with no `to` (or a `to` after now), read at 09:00:45: the window is 08:00:00 to 09:00:15,
    # 3615 seconds, 61 minutes (cubepath-api resolve_window: the minutes of the range rounded up)
    start, now = 1797321600, 1797325245
    for window in ({'from': '2026-12-15T08:00:00Z'}, {'from': start, 'to': '2026-12-15T12:00:00Z'}):
        out = fetch('top-urls', window, {'cdnTopUrls': []}, now=now)[0]
        assert (out['from'], out['to'], out['period_minutes']) == ('2026-12-15T08:00:00Z', '2026-12-15T09:00:15Z', 61)
        out = fetch('requests', window, {'cdnRequests': []}, now=now)[0]
        assert (out['from'], out['to']) == ('2026-12-15T08:00:00Z', '2026-12-15T09:00:15Z')
    # summary measures the window of its answer, the one the server read (here at 09:00:30 by its clock)
    out = fetch('summary', {'from': '2026-12-15T08:00:00Z'}, empty_summary(start, start + 3600), now=now)[0]
    assert (out['from'], out['to'], out['period_minutes']) == ('2026-12-15T08:00:00Z', '2026-12-15T09:00:00Z', 60)
