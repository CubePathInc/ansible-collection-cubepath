# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)
from __future__ import absolute_import, division, print_function
__metaclass__ = type

# Contract tests against the shared REST shape fixtures (tests/fixtures/restshape, copied from cubepath-graphql
# testdata/restshape): for each route the collection reads from GraphQL, the REST request becomes the module
# arguments, the GraphQL query it sends must carry the variables of the fixture, and the GraphQL answer of the
# fixture must come back as the REST answer of the fixture (the output of the module did not change).
#
# The differences that are on purpose are listed in each test and in docs: `from`/`to` of the metrics other
# than the summary are computed from the clock for the last `minutes` (the absolute windows are tested against the
# live API in test_cdn_metrics_live.py), `country_name` is the country code (what the REST route gave),
# and the fixture of the node metrics has no allocatable CPU (added here) and only one VPS series.

import json
import os

import pytest

from ansible_collections.cubepathinc.cloud.plugins.module_utils import (
    cubepath_cdn_metrics, cubepath_ddos_traffic, cubepath_metrics_graphql,
)
from ansible_collections.cubepathinc.cloud.plugins.module_utils.cubepath_graphql import parse_datetime

FIXTURES = os.path.join(os.path.dirname(__file__), '..', '..', '..', 'fixtures', 'restshape')
DOMAIN = 'www.shop.example'


def load(route, name):
    with open(os.path.join(FIXTURES, route, name)) as f:
        return json.load(f)


def routes():
    with open(os.path.join(FIXTURES, 'index.json')) as f:
        return [r['id'] for r in json.load(f)['routes']]


class FakeAPI(object):
    """Answers a GraphQL operation with the data of the fixture and records what was asked."""

    def __init__(self, data):
        self.data = data
        self.calls = []

    def graphql(self, query, variables=None):
        self.calls.append((query, variables))
        return self.data


def without_nulls(value):
    return dict((k, v) for k, v in value.items() if v is not None)


def root_field(query):
    return query.split('{', 1)[1].strip().split('(')[0].split()[0]


def asked(api, route):
    """The single operation sent, with its variables compared to the fixture's (a null is not sent)."""
    assert len(api.calls) == 1
    query, variables = api.calls[0]
    expected = without_nulls(load(route, 'graphql.variables.json'))
    assert without_nulls(variables or {}) == expected
    return query


def fixture_query_root(route):
    with open(os.path.join(FIXTURES, route, 'graphql.query.graphql')) as f:
        return root_field(f.read())


CDN_ROUTES = [r for r in routes() if r.startswith('cdn-metrics-') and r != 'cdn-metrics-top-ja4']


def test_every_fixture_of_the_collection_is_covered():
    covered = set(CDN_ROUTES) | {
        'ddos-traffic-capture', 'ddos-traffic-stats', 'kubernetes-metrics', 'kubernetes-node-metrics',
        'object-storage-usage', 'managed-database-metrics', 'managed-database-detail',
    }
    # top-ja4 is not one of the metrics of cdn_zone_info (no module option asks for it)
    assert set(routes()) == covered | {'cdn-metrics-top-ja4'}


@pytest.mark.parametrize('route', CDN_ROUTES)
def test_cdn_metrics_keep_their_rest_output(route):
    request = load(route, 'rest.request.json')
    expected = load(route, 'rest.response.json')
    parts = request['path'].strip('/').split('/')
    zone, metric = parts[2], parts[4]
    filters = dict(request['query'])
    minutes = filters.pop('minutes')

    api = FakeAPI(load(route, 'graphql.response.json')['data'])
    # `to` of the REST answer is the end of the window cut 30 seconds before the call
    now = parse_datetime(expected['to'])[1] // 1000000 + 30
    out = cubepath_cdn_metrics.fetch(api, zone, DOMAIN, metric, minutes, filters, now=now)

    query = asked(api, route)
    assert fixture_query_root(route) in query
    if route == 'cdn-metrics-top-countries':
        # the REST route put the code in country_name (the fixture gives the English name)
        for row in expected['data']:
            row['country_name'] = row['country_code']
    assert out == expected


def test_cdn_summary_without_compare_has_null_previous_and_delta():
    data = {'cdnSummary': dict(load('cdn-metrics-summary', 'graphql.response.json')['data']['cdnSummary'])}
    del data['cdnSummary']['previous']
    del data['cdnSummary']['delta']
    api = FakeAPI(data)
    out = cubepath_cdn_metrics.fetch(api, 'z', DOMAIN, 'summary', 60, {})
    assert out['previous'] is None and out['delta'] is None
    assert 'previous' not in api.calls[0][0]
    assert 'compare' not in api.calls[0][1]


def test_ddos_capture_keeps_its_rest_output():
    route = 'ddos-traffic-capture'
    body = dict(load(route, 'rest.request.json')['body'])
    api = FakeAPI(load(route, 'graphql.response.json')['data'])
    start, end, ip = body.pop('start_time'), body.pop('end_time'), body.pop('destination_ip')
    variables, empty, start_text, end_text, low, high = cubepath_ddos_traffic.capture_filter(ip, start, end, body)
    assert not empty
    assert variables == load(route, 'graphql.variables.json')['filter']
    expected = load(route, 'rest.response.json')
    # The packets of the fixture are inside the five minutes of its request; the exact edges are tested apart.
    out = cubepath_ddos_traffic.capture_to_rest(api.data['ddosTrafficCapture'], start_text, end_text, 0, 1 << 62)
    assert out == expected
    out = cubepath_ddos_traffic.capture(api, ip, start, end, body)
    assert out == expected and out['total_logs'] == 2
    assert api.calls[0][1] == {'filter': variables}


def test_ddos_stats_keeps_its_rest_output():
    route = 'ddos-traffic-stats'
    body = load(route, 'rest.request.json')['body']
    api = FakeAPI(load(route, 'graphql.response.json')['data'])
    out = cubepath_ddos_traffic.stats(api, body['start_time'], body['end_time'], body['destination_ips'], body['interval'])
    assert api.calls[0][1] == load(route, 'graphql.variables.json')
    assert out == load(route, 'rest.response.json')


def test_kubernetes_cluster_metrics_keep_their_rest_output():
    route = 'kubernetes-metrics'
    api = FakeAPI(load(route, 'graphql.response.json')['data'])
    out = cubepath_metrics_graphql.cluster_metrics(api, 'u', '1h')
    assert api.calls[0][1] == {'uuid': 'u', 'range': 'H1'}
    assert out == load(route, 'rest.response.json')


def test_kubernetes_node_metrics_keep_their_rest_output():
    route = 'kubernetes-node-metrics'
    data = load(route, 'graphql.response.json')['data']
    # the fixture leaves out the allocatable CPU the ratio is turned back into millicores with (2000 m)
    data['kubernetesCluster']['nodes'][0]['allocatable'] = {'cpuM': 2000}
    api = FakeAPI(data)
    out = cubepath_metrics_graphql.node_metrics(api, 'u', 'worker-1', '1h')
    expected = load(route, 'rest.response.json')
    assert api.calls[0][1]['range'] == 'H1'
    got = dict((k, v) for k, v in out['metrics'].items() if k in expected['metrics'])
    assert dict(out, metrics=got) == expected
    # the fixture holds the six VPS series of the REST route, so all of them are compared above
    assert out['metrics']['vps_memory_usage'] == expected['metrics']['vps_memory_usage'] != []
    assert set(out['metrics']) == {'ready', 'cpu_m', 'mem_bytes'} | set('vps_%s' % n for n in cubepath_metrics_graphql.VPS_METRICS)


def test_object_storage_usage_keeps_its_rest_output():
    route = 'object-storage-usage'
    api = FakeAPI(load(route, 'graphql.response.json')['data'])
    period = load(route, 'rest.request.json')['query']['period']
    out = cubepath_metrics_graphql.usage(api, period)
    assert api.calls[0][1] == {'period': period}
    assert without_nulls(api.calls[0][1]) == without_nulls(load(route, 'graphql.variables.json'))
    assert out == load(route, 'rest.response.json')


def test_managed_database_metrics_keep_their_rest_output():
    route = 'managed-database-metrics'
    api = FakeAPI(load(route, 'graphql.response.json')['data'])
    request = load(route, 'rest.request.json')
    out = cubepath_metrics_graphql.managed_database_metrics(
        api, load(route, 'graphql.variables.json')['uuid'], request['query']['time_range'],
        request['query']['metrics'].split(','))
    assert api.calls[0][1] == load(route, 'graphql.variables.json')
    assert root_field(api.calls[0][0]) == fixture_query_root(route)
    assert out == load(route, 'rest.response.json')


def test_managed_database_state_keeps_its_rest_output():
    route = 'managed-database-detail'
    api = FakeAPI(load(route, 'graphql.response.json')['data'])
    out = cubepath_metrics_graphql.managed_database_state(api, load(route, 'graphql.variables.json')['uuid'])
    assert api.calls[0][1] == load(route, 'graphql.variables.json')
    assert out == load(route, 'rest.response.json')


def test_managed_database_state_when_the_metrics_are_down_or_never_polled():
    down = cubepath_metrics_graphql.mdb_state_to_rest(
        {'engineVersion': None, 'metricsAvailable': False, 'health': None, 'nodes': []})
    assert down == {'engine_version': None, 'health': None, 'metrics_available': False, 'nodes': []}
    clickhouse = cubepath_metrics_graphql.mdb_state_to_rest({
        'engineVersion': '25.8', 'metricsAvailable': True, 'nodes': [],
        'health': {'polledAt': 5, 'up': True, 'role': None, 'nodesTotal': None, 'nodesUp': None,
                   'details': {'queriesRunning': 2, 'mergesRunning': 0, 'rdbBgsaveOk': None, 'aofWriteOk': True}},
    })
    assert clickhouse['health']['role'] is None and clickhouse['health']['nodes_total'] is None
    assert clickhouse['health']['details'] == {'queries_running': 2, 'merges_running': 0, 'aof_write_ok': True}
