# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)
from __future__ import absolute_import, division, print_function
__metaclass__ = type

# The info modules that read the public GraphQL schema: they send GraphQL (never the old REST route), keep
# their options and give the REST-shaped output.

import json
import os

import pytest

from ansible.module_utils import basic
from ansible_collections.cubepathinc.cloud.plugins.module_utils import cubepath_cdn_metrics
from ansible_collections.cubepathinc.cloud.plugins.module_utils.cubepath_api import CubePathAPIError
from ansible_collections.cubepathinc.cloud.plugins.modules import (
    cdn_zone_info, ddos_traffic_info, kubernetes_info, managed_database_info, object_storage_info,
)

FIXTURES = os.path.join(os.path.dirname(__file__), '..', '..', '..', 'fixtures', 'restshape')
GRAPHQL = ('POST', '/graphql')
ZONE = '3f0c9b1e-5a6d-4c7e-9f21-0a1b2c3d4e5f'
CLUSTER = '9e8d7c6b-5a49-4382-9a1b-0c1d2e3f4a5b'
MDB = '5b4a3928-1716-4504-b3a2-918273645546'


def fixture(route, name='graphql.response.json'):
    with open(os.path.join(FIXTURES, route, name)) as f:
        return json.load(f)


def graphql_calls(api):
    return [c[2] for c in api.calls if c[1] == '/graphql']


def rest_calls(api):
    return [c for c in api.calls if c[1] != '/graphql']


def answers(*routes):
    """One GraphQL answer made of the data of several fixtures, whichever field the query asks for."""
    data = {}
    for route in routes:
        data.update(fixture(route)['data'])
    return lambda payload, params: dict((k, v) for k, v in data.items() if k in payload['query'])


def test_zone_metrics_are_read_from_graphql_with_the_domain_of_the_zone(run):
    status, result, api = run(cdn_zone_info, {
        'zone_uuid': ZONE, 'metrics': ['summary', 'top-urls'], 'metrics_minutes': 30,
        'metrics_filters': {'limit': 4},
    }, {
        ('GET', '/cdn/zones/%s' % ZONE): {'uuid': ZONE, 'domain': 'www.shop.example'},
        GRAPHQL: answers('cdn-metrics-summary', 'cdn-metrics-top-urls'),
    })
    assert status == 'exit' and not result['changed']
    assert result['zones'] == [{'uuid': ZONE, 'domain': 'www.shop.example'}]
    summary, top = result['metrics']['summary'], result['metrics']['top-urls']
    assert summary['domain'] == top['domain'] == 'www.shop.example'
    assert summary['zone_uuid'] == ZONE and summary['period_minutes'] == 30
    assert summary['from'] == '2026-12-01T09:29:30Z' and summary['total_requests'] == 1013100
    assert top['data'][0] == {'url': '/', 'requests': 210000, 'bandwidth': 9100000000}
    # no REST metrics route: only the zone is read from REST
    assert [c[1] for c in rest_calls(api)] == ['/cdn/zones/%s' % ZONE]
    variables = [v['variables'] for v in graphql_calls(api)]
    assert variables[0] == {'zoneUuid': ZONE, 'minutes': 30}
    assert variables[1] == {'zoneUuid': ZONE, 'minutes': 30, 'limit': 4}


def test_zone_metrics_a_graphql_refusal_ends_the_module_and_no_rest_route_is_tried(monkeypatch, set_module_args):
    from ansible.module_utils import basic
    from ansible_collections.cubepathinc.cloud.plugins.module_utils import cubepath_api

    class Failed(Exception):
        pass

    sent = []

    class Answer(object):
        def __init__(self, body):
            self.body = json.dumps(body).encode()

        def getcode(self):
            return 200

        def read(self):
            return self.body

    def open_url(url, method=None, headers=None, data=None, timeout=None, validate_certs=None):
        sent.append((method, url))
        if url.endswith('/graphql'):
            return Answer({'errors': [{'message': 'cdn_visitors:view is needed', 'extensions': {
                'code': 'FORBIDDEN', 'reason': 'visitor_permission', 'field': 'cdnTopUserAgents'}}]})
        return Answer({'uuid': ZONE, 'domain': 'www.shop.example'})

    def fail_json(self, **kwargs):
        raise Failed(kwargs)

    monkeypatch.setattr(cubepath_api, 'open_url', open_url)
    monkeypatch.setattr(basic.AnsibleModule, 'fail_json', fail_json)
    set_module_args({'api_token': 't', 'api_url': 'https://api.example.test', 'zone_uuid': ZONE,
                     'metrics': ['top-user-agents']})
    failure = None
    try:
        cdn_zone_info.main()
    except Failed as error:
        failure = error.args[0]
    else:
        raise AssertionError('the module did not fail')
    assert failure['msg'] == ('API request failed: POST https://api.example.test/graphql - '
                              'cdn_visitors:view is needed (visitor_permission)')
    assert failure['status'] == 403
    assert sent == [('GET', 'https://api.example.test/cdn/zones/%s' % ZONE),
                    ('POST', 'https://api.example.test/graphql')]


def test_zone_metrics_a_bad_status_range_is_refused_like_the_rest_route(run):
    status, result, api = run(cdn_zone_info, {
        'zone_uuid': ZONE, 'metrics': ['summary'], 'metrics_filters': {'status_range': '9xx'},
    }, {('GET', '/cdn/zones/%s' % ZONE): {'domain': 'a.example'}})
    assert status == 'fail' and 'status_range must be one of 2xx, 3xx, 4xx, 5xx' in result['msg']
    assert graphql_calls(api) == []


# A WAF rule of another zone of the organization (the case of the live smoke of 2026-12-15).
OTHER_ZONE_RULE = '2d413bf2-8694-4345-987f-a809198064a5'
ZONE_RULE = '9a8b7c6d-1111-4222-8333-444455556666'


def test_zone_metrics_rule_names_of_the_system_go_in_lower_case_like_the_rest_route(run):
    # REST lower-cased the names of the system (cdn_query.rule_names); the log holds them in lower case
    status, result, api = run(cdn_zone_info, {
        'zone_uuid': ZONE, 'metrics': ['summary', 'blocked'],
        'metrics_filters': {'from': '2026-12-01T00:00:00Z', 'to': '2026-12-15T00:00:00Z', 'rule': 'BF_TOOL, Bf_Js,bf_tool'},
    }, {
        ('GET', '/cdn/zones/%s' % ZONE): {'domain': 'a.example'},
        GRAPHQL: answers('cdn-metrics-summary', 'cdn-metrics-blocked'),
    })
    assert status == 'exit'
    assert [c['variables']['filter'] for c in graphql_calls(api)] == [{'rules': ['bf_tool', 'bf_js']}] * 2
    # a name of the system is no rule of the zone: nothing is looked up
    assert [c[1] for c in rest_calls(api)] == ['/cdn/zones/%s' % ZONE]


def test_zone_metrics_rule_uuids_are_checked_once_against_the_rules_of_the_zone(run):
    status, result, api = run(cdn_zone_info, {
        'zone_uuid': ZONE, 'metrics': ['summary', 'blocked'],
        'metrics_filters': {'rule': '%s,BF_JS,%s' % (ZONE_RULE.upper(), ZONE_RULE)},
    }, {
        ('GET', '/cdn/zones/%s' % ZONE): {'domain': 'a.example'},
        ('GET', '/cdn/zones/%s/rules/%s' % (ZONE, ZONE_RULE)): {'uuid': ZONE_RULE, 'rule_type': 'js_challenge'},
        GRAPHQL: answers('cdn-metrics-summary', 'cdn-metrics-blocked'),
    })
    assert status == 'exit'
    assert [c[1] for c in rest_calls(api)] == ['/cdn/zones/%s' % ZONE, '/cdn/zones/%s/rules/%s' % (ZONE, ZONE_RULE)]
    assert [c['variables']['filter'] for c in graphql_calls(api)] == [{'rules': [ZONE_RULE, 'bf_js']}] * 2


def test_zone_metrics_a_rule_filter_with_a_bad_entry_is_refused_before_any_rule_is_looked_up(run):
    # REST refused the list (400) before it looked for the rules of the zone (404): GraphQL refuses it the same way
    status, result, api = run(cdn_zone_info, {
        'zone_uuid': ZONE, 'metrics': ['summary'], 'metrics_filters': {'rule': 'not a rule,%s' % OTHER_ZONE_RULE},
    }, {('GET', '/cdn/zones/%s' % ZONE): {'domain': 'a.example'}, GRAPHQL: answers('cdn-metrics-summary')})
    assert [c[1] for c in rest_calls(api)] == ['/cdn/zones/%s' % ZONE]
    assert graphql_calls(api)[0]['variables']['filter'] == {'rules': ['not a rule', OTHER_ZONE_RULE]}


def rule_uuid(n):
    return '%08x-1111-4222-8333-444455556666' % n


# REST took at most 20 entries in `rule` (cubepath-api adapters/cdn.py parse_rule_filter, MAX_RULES), counted as they
# came: a longer list was a 400 before a repeated entry was dropped and before any rule was looked up. GraphQL only
# caps the names once the uuids are expanded (80, a uuid counts four).
@pytest.mark.parametrize('rule', [
    # 21 names of the system: 21 names for GraphQL, which takes them
    ','.join('bf_x%d' % i for i in range(21)),
    # 25 times one name: one name for GraphQL
    ','.join(['BF_JS'] * 25),
    # 22 uuids: GraphQL refuses its 88 names, but only after the 22 rules were looked up
    ','.join(rule_uuid(i) for i in range(22)),
    # 21 entries with one that is no rule: the count goes first
    ','.join(['not a rule'] + ['bf_js'] * 20),
    # a YAML list counts the same
    ['bf_js'] * 21,
], ids=['21-names', 'one-name-25-times', '22-uuids', 'no-rule-counted-first', 'yaml-list'])
def test_zone_metrics_a_rule_filter_of_more_than_20_entries_is_refused_like_the_rest_route(run, rule):
    status, result, api = run(cdn_zone_info, {
        'zone_uuid': ZONE, 'metrics': ['summary', 'blocked'], 'metrics_filters': {'rule': rule},
    }, {
        ('GET', '/cdn/zones/%s' % ZONE): {'domain': 'a.example'},
        GRAPHQL: answers('cdn-metrics-summary', 'cdn-metrics-blocked'),
    })
    assert status == 'fail'
    assert result['msg'] == ('API request failed: GET /cdn/zones/%s/metrics - '
                             'The rule filter takes at most 20 values' % ZONE)
    # no rule is looked up and no metric is read
    assert [c[1] for c in rest_calls(api)] == ['/cdn/zones/%s' % ZONE]
    assert graphql_calls(api) == []


def test_zone_metrics_a_rule_filter_of_20_entries_is_taken_with_its_repeated_entries(run):
    uuids = [rule_uuid(i) for i in range(10)]
    status, result, api = run(cdn_zone_info, {
        'zone_uuid': ZONE, 'metrics': ['summary'], 'metrics_filters': {'rule': ','.join(uuids + ['BF_JS'] * 10)},
    }, {('GET', '/cdn/zones/%s' % ZONE): {'domain': 'a.example'}, GRAPHQL: answers('cdn-metrics-summary')})
    assert status == 'exit'
    assert [c[1] for c in rest_calls(api)] == ['/cdn/zones/%s' % ZONE] + [
        '/cdn/zones/%s/rules/%s' % (ZONE, u) for u in uuids]
    assert graphql_calls(api)[0]['variables']['filter'] == {'rules': uuids + ['bf_js']}


def test_zone_metrics_the_graphql_request_of_a_rule_filter_of_more_than_20_entries_is_refused():
    with pytest.raises(cubepath_cdn_metrics.FilterError, match='^The rule filter takes at most 20 values$'):
        cubepath_cdn_metrics.build_request('summary', ZONE, 60, {'rule': ','.join(['bf_js'] * 21)})


class Served(object):
    """An answer of open_url."""

    def __init__(self, body):
        self.body = json.dumps(body).encode()

    def getcode(self):
        return 200

    def read(self):
        return self.body


def test_zone_metrics_a_rule_uuid_of_another_zone_fails_with_rule_not_found_like_the_rest_route(monkeypatch, set_module_args):
    import io
    from ansible.module_utils.six.moves.urllib.error import HTTPError
    from ansible_collections.cubepathinc.cloud.plugins.module_utils import cubepath_api

    class Failed(Exception):
        pass

    sent = []

    def open_url(url, method=None, headers=None, data=None, timeout=None, validate_certs=None):
        sent.append((method, url))
        if '/rules/' in url:
            # the answer of GET /cdn/zones/{zone}/rules/{rule} for a rule of another zone
            raise HTTPError(url, 404, 'Not Found', {}, io.BytesIO(b'{"detail":"Rule not found"}'))
        if url.endswith('/graphql'):
            return Served({'data': fixture('cdn-metrics-summary')['data']})
        return Served({'uuid': ZONE, 'domain': 'www.shop.example'})

    def fail_json(self, **kwargs):
        raise Failed(kwargs)

    monkeypatch.setattr(cubepath_api, 'open_url', open_url)
    monkeypatch.setattr(basic.AnsibleModule, 'fail_json', fail_json)
    set_module_args({'api_token': 't', 'api_url': 'https://api.example.test', 'zone_uuid': ZONE,
                     'metrics': ['summary'], 'metrics_filters': {
                         'from': '2026-12-01T00:00:00Z', 'to': '2026-12-15T00:00:00Z', 'rule': OTHER_ZONE_RULE}})
    failure = None
    try:
        cdn_zone_info.main()
    except Failed as error:
        failure = error.args[0]
    else:
        raise AssertionError('the module did not fail')
    rule = 'https://api.example.test/cdn/zones/%s/rules/%s' % (ZONE, OTHER_ZONE_RULE)
    assert failure['msg'] == 'API request failed: GET %s - Rule not found' % rule
    # no metric is read
    assert sent == [('GET', 'https://api.example.test/cdn/zones/%s' % ZONE), ('GET', rule)]


def test_zone_metrics_filters_become_the_graphql_filter():
    query, variables, field, key = cubepath_cdn_metrics.build_request('top-urls', ZONE, 60, {
        'country': 'es, us', 'asn': '64496,64497', 'status_range': '4xx', 'cache_status': 'miss',
        'device_type': 'bot', 'path_prefix': '/static', 'host': 'a.example', 'method': 'GET,POST', 'pop': 'BCN01',
        'rule': 'r1', 'client_ip': '192.0.2.7', 'referer_host': '-', 'http_version': '2', 'tls_version': '1.3',
        'content_type': 'image/', 'ja4': 'abc', 'limit': 5, 'from': '2026-12-01T09:00:00Z', 'to': 1796119170,
    })
    assert field == 'cdnTopUrls' and key == 'top-urls'
    assert variables == {
        'zoneUuid': ZONE, 'minutes': 60, 'from': 1796115600, 'to': 1796119170, 'limit': 5,
        'filter': {
            'countries': ['ES', 'US'], 'asns': [64496, 64497], 'statusRange': {'min': 400, 'max': 500},
            'cacheStatus': 'MISS', 'deviceType': 'BOT', 'pathPrefix': '/static', 'hosts': ['a.example'],
            'methods': ['GET', 'POST'], 'pops': ['BCN01'], 'rules': ['r1'], 'clientIp': '192.0.2.7',
            'refererHost': '-', 'httpVersions': ['2'], 'tlsVersions': ['1.3'], 'contentTypes': ['image/'],
            'ja4s': ['abc'],
        },
    }
    assert 'from: $from' in query and 'filter: $filter' in query


def test_a_status_wins_over_the_range_and_a_route_leaves_out_its_own_breakdown():
    variables = cubepath_cdn_metrics.build_request(
        'top-urls', ZONE, 60, {'status': '404', 'status_range': '5xx'})[1]
    assert variables['filter'] == {'statuses': [404]}
    for metric, ignored in (('top-countries', {'country': 'ES'}), ('top-asn', {'asn': '1'}), ('pops', {'pop': 'BCN'}),
                            ('status-codes', {'status': '200', 'status_range': '2xx'}),
                            ('blocked', {'cache_status': 'HIT', 'status': '403'})):
        assert 'filter' not in cubepath_cdn_metrics.build_request(metric, ZONE, 60, ignored)[1]


def test_bandwidth_by_region_and_summary_compare_are_options_of_the_filters():
    query, variables, field, key = cubepath_cdn_metrics.build_request('bandwidth', ZONE, 30, {'group_by': 'region'})
    assert (field, key) == ('cdnBandwidthByRegion', 'bandwidth-region') and 'intervalSeconds' not in variables
    query, variables, field, key = cubepath_cdn_metrics.build_request('summary', ZONE, 30, {'compare': 'previous_period'})
    assert variables['compare'] == 'PREVIOUS_PERIOD' and 'previous {' in query and 'delta {' in query


def test_ddos_stats_and_packets_read_graphql(run):
    body = fixture('ddos-traffic-stats', 'rest.request.json')['body']
    status, result, api = run(ddos_traffic_info, {
        'query': 'stats', 'start_time': body['start_time'], 'end_time': body['end_time'],
        'destination_ips': body['destination_ips'], 'interval': body['interval'],
    }, {GRAPHQL: answers('ddos-traffic-stats')})
    assert status == 'exit'
    assert result['traffic'] == fixture('ddos-traffic-stats', 'rest.response.json')
    assert rest_calls(api) == []
    assert graphql_calls(api)[0]['variables'] == fixture('ddos-traffic-stats', 'graphql.variables.json')

    status, result, api = run(ddos_traffic_info, {
        'query': 'packets', 'destination_ip': '192.0.2.50', 'start_time': '2026-12-01T09:00:00Z',
        'end_time': '2026-12-01T10:00:00Z', 'filters': {'include_protocols': ['udp'], 'limit': 100},
    }, {GRAPHQL: answers('ddos-traffic-capture')})
    assert status == 'exit' and result['traffic']['total_logs'] == 2
    assert result['traffic']['logs'][1]['action'] == 'PASS' and result['traffic']['logs'][1]['src_country'] == 'US'
    sent = graphql_calls(api)[0]['variables']['filter']
    assert sent['includeProtocols'] == ['UDP'] and sent['limit'] == 100


def test_ddos_capture_keeps_the_exact_edges_and_the_empty_port_list():
    from ansible_collections.cubepathinc.cloud.plugins.module_utils import cubepath_ddos_traffic as t
    rows = fixture('ddos-traffic-capture')['data']['ddosTrafficCapture']
    start, end = '2026-12-01T09:02:02.500000Z', '2026-12-01T09:02:03Z'
    variables, empty, start_text, end_text, low, high = t.capture_filter('192.0.2.50', start, end, {})
    assert (variables['startTime'], variables['endTime'], variables['limit']) == (1796115722, 1796115723, 20000)
    out = t.capture_to_rest(rows, start_text, end_text, low, high)
    # only the packet of 09:02:02.900001 is inside the exact window
    assert [log['src_ip'] for log in out['logs']] == ['203.0.113.9'] and out['start_time'] == '2026-12-01T09:02:02.500000+00:00'
    empty = t.capture_filter('192.0.2.50', start, end, {'include_dst_ports': [70000]})[1]
    assert empty
    variables, empty = t.capture_filter('192.0.2.50', start, end, {'exclude_dst_ports': [70000, 53, 53]})[:2]
    assert not empty and variables['excludeDstPorts'] == [53]


def test_ddos_stats_without_the_edge_side(run):
    data = fixture('ddos-traffic-stats')['data']
    data['ddosTrafficStats']['edge'] = None
    status, result, api = run(ddos_traffic_info, {
        'query': 'stats', 'start_time': '2026-12-01T09:00:00Z', 'end_time': '2026-12-01T09:02:00Z',
    }, {GRAPHQL: data})
    traffic = result['traffic']
    assert traffic['edge_available'] is False and traffic['total_packets'] is None
    assert traffic['buckets'][1]['total_count'] is None and traffic['buckets'][1]['dropped_count'] == 52000


def test_kubernetes_metrics_read_graphql(run):
    cluster = {'uuid': CLUSTER, 'name': 'prod'}
    data = fixture('kubernetes-node-metrics')['data']
    data['kubernetesCluster']['nodes'][0]['allocatable'] = {'cpuM': 2000}
    status, result, api = run(kubernetes_info, {
        'cluster': 'prod', 'gather': ['metrics', 'node_metrics'], 'node_name': 'worker-1', 'time_range': '1h',
    }, {
        ('GET', '/kubernetes/'): [cluster], ('GET', '/kubernetes'): [cluster],
        ('GET', '/kubernetes/%s' % CLUSTER): cluster,
        GRAPHQL: lambda payload, params: data if 'nodes' in payload['query'] else fixture('kubernetes-metrics')['data'],
    })
    assert status == 'exit', result
    assert result['metrics'] == fixture('kubernetes-metrics', 'rest.response.json')
    assert result['node_metrics']['metrics']['cpu_m'] == [[1796116800, 400.0], [1796117100, 500.0], [1796117400, 450.0]]
    assert not [c for c in rest_calls(api) if c[1].endswith('/metrics')]
    assert graphql_calls(api)[0]['variables'] == {'uuid': CLUSTER, 'range': 'H1'}


def test_kubernetes_node_metrics_of_an_unknown_node_fail_like_a_404(run):
    cluster = {'uuid': CLUSTER, 'name': 'prod'}
    status, result, api = run(kubernetes_info, {
        'cluster': 'prod', 'gather': ['node_metrics'], 'node_name': 'worker-9',
    }, {
        ('GET', '/kubernetes/'): [cluster], ('GET', '/kubernetes'): [cluster],
        GRAPHQL: lambda payload, params: fixture('kubernetes-node-metrics')['data'],
    })
    assert status == 'fail' and 'worker-9/metrics - Node not found' in result['msg']


def test_object_storage_usage_reads_graphql_with_its_filters(run):
    status, result, api = run(object_storage_info, {
        'gather': ['usage'], 'period': '2026-11', 'project_id': 12, 'tier': 'standard', 'tags': {'env': 'prod'},
    }, {GRAPHQL: answers('object-storage-usage')})
    assert status == 'exit'
    assert result['usage'] == fixture('object-storage-usage', 'rest.response.json')
    assert graphql_calls(api)[0]['variables'] == {
        'period': '2026-11', 'projectId': '12', 'tier': 'standard', 'tag': ['env=prod']}
    assert [c for c in rest_calls(api) if 'usage' in c[1]] == []


def mdb_routes(graphql):
    detail = {'uuid': MDB, 'name': 'app-db', 'engine': 'postgresql', 'status': 'active', 'replicas': 3,
              'engine_version': 'STALE', 'health': {'up': False}, 'nodes': [], 'metrics_available': False}
    routes = {('GET', '/managed-databases/'): [detail], ('GET', '/managed-databases'): [detail],
              ('GET', '/managed-databases/%s' % MDB): detail}
    routes[GRAPHQL] = graphql
    return routes


def mdb_answers(payload, params):
    """Both fixtures answer the field managedDatabase: the one of the operation asked for."""
    route = 'managed-database-metrics' if 'ManagedDatabaseMetrics' in payload['query'] else 'managed-database-detail'
    return fixture(route)['data']


def test_managed_database_blocks_and_metrics_read_graphql(run):
    status, result, api = run(managed_database_info, {
        'managed_database': 'app-db', 'gather': ['metrics'], 'metrics': ['cpu', 'connections'], 'time_range': '1h',
    }, mdb_routes(mdb_answers))
    assert status == 'exit', result
    expected = fixture('managed-database-detail', 'rest.response.json')
    detail = result['managed_database']
    for key in ('engine_version', 'health', 'metrics_available', 'nodes'):
        assert detail[key] == expected[key]
    # the inventory of the detail is the one of REST, untouched
    assert detail['name'] == 'app-db' and detail['replicas'] == 3
    assert result['metrics'] == fixture('managed-database-metrics', 'rest.response.json')
    assert not [c for c in rest_calls(api) if c[1].endswith('/metrics')]
    sent = graphql_calls(api)
    assert sent[0]['variables'] == {'uuid': MDB}
    # the fixture names real MDB series (cpu, connections); the module takes the names of its choices
    assert sent[1]['variables'] == dict(fixture('managed-database-metrics', 'graphql.variables.json'), metrics=['cpu', 'connections'])


def test_managed_database_metrics_default_range_and_names(run):
    status, result, api = run(managed_database_info, {
        'managed_database': 'app-db', 'gather': ['metrics'],
    }, mdb_routes(mdb_answers))
    assert status == 'exit'
    assert graphql_calls(api)[1]['variables'] == {'uuid': MDB, 'range': 'H1'}


def test_managed_database_metrics_names_are_not_a_closed_list(run):
    # F15-PLAN-03: replication_lag_seconds, selects... were refused by the module's choices
    names = ['replication_lag_seconds', 'replication_lag_bytes', 'selects', 'cpu']
    status, result, api = run(managed_database_info, {
        'managed_database': 'app-db', 'gather': ['metrics'], 'metrics': names,
    }, mdb_routes(mdb_answers))
    assert status == 'exit', result
    assert graphql_calls(api)[1]['variables']['metrics'] == names


def test_managed_database_range_without_a_preset_fails_before_the_request(run):
    status, result, api = run(managed_database_info, {
        'managed_database': 'app-db', 'gather': ['metrics'], 'time_range': '2h',
    }, mdb_routes(lambda payload, params: fixture('managed-database-detail')['data']))
    assert status == 'fail' and 'time_range must be one of' in result['msg']
    assert len(graphql_calls(api)) == 1  # only the state of the detail


def test_managed_database_unknown_to_graphql_keeps_the_rest_detail(run):
    status, result, api = run(managed_database_info, {'managed_database': 'app-db'},
                              mdb_routes(lambda payload, params: {'managedDatabase': None}))
    assert status == 'exit', result
    detail = result['managed_database']
    assert detail['engine_version'] == 'STALE' and detail['health'] == {'up': False} and detail['name'] == 'app-db'
    assert [c for c in rest_calls(api) if c[1].endswith('/health')] == []


def _graphql_fails(code, status):
    def respond(payload, params):
        raise CubePathAPIError('API request failed: POST https://api.cubepath.com/graphql - nope',
                               error_code=code, status=status)
    return respond


def test_managed_database_graphql_failure_keeps_the_rest_detail_and_the_credentials(run):
    # A GraphQL outage, a 429 or a missing scope must not break a play that only reads the credentials.
    for code, status in (('INTERNAL_ERROR', 500), ('RATE_LIMITED', 429), ('FORBIDDEN', 403), (None, 502)):
        routes = mdb_routes(_graphql_fails(code, status))
        routes[('GET', '/managed-databases/%s/credentials' % MDB)] = {'host': 'db.example', 'port': 5432}
        st, result, api = run(managed_database_info, {'managed_database': 'app-db', 'gather': ['credentials']}, routes)
        assert st == 'exit', result
        assert result['managed_database']['engine_version'] == 'STALE'
        assert result['managed_database']['nodes'] == []
        assert result['credentials']['host'] == 'db.example'
        assert len(graphql_calls(api)) == 1


def test_managed_database_metrics_still_fail_without_graphql(run):
    # The metrics have no REST copy to keep: a failed GraphQL read of the metrics still fails the task.
    def respond(payload, params):
        if 'ManagedDatabaseMetrics' in payload['query']:
            # what CubePathAPI.graphql does on METRICS_UNAVAILABLE (fail_json is the one of the test harness)
            basic.AnsibleModule.fail_json(None, msg='API request failed: POST https://api.cubepath.com/graphql - '
                                                    'Metrics are temporarily unavailable.')
        return fixture('managed-database-detail')['data']
    st, result, api = run(managed_database_info, {'managed_database': 'app-db', 'gather': ['metrics']}, mdb_routes(respond))
    assert st == 'fail' and 'temporarily unavailable' in result['msg']
