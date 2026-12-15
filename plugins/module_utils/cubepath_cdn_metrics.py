# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)
from __future__ import absolute_import, division, print_function
__metaclass__ = type

# CDN traffic metrics of a zone, read from the public GraphQL schema (cdn* fields) and given back in the shape
# the REST routes `/cdn/zones/{zone}/metrics/*` had, so the output of `cdn_zone_info` does not change.
#
# What GraphQL does not carry is rebuilt here, as the REST routes did on the server:
#   - `domain` comes from the zone and `zone_uuid` from the module arguments;
#   - `from` and `to` (the window read) are the ones of the answer for `summary`; for the other metrics they
#     are the `from`/`to` of the filters (`to` never later than 30 seconds ago), or for the last `minutes` they
#     are computed from the clock the way the server cuts a window (the last 30 seconds are left out);
#   - `period_minutes` is the length of that window: `minutes`, or the minutes of `from`/`to` rounded up. Only
#     the routes that had it give it: `requests`, `bandwidth`, `cache` and `file-extensions` have none;
#   - `cache` sums the buckets into the totals and the hit rates (a bucket only for the HIT and MISS rows),
#     `top-asn` falls back to `AS<n>` for an empty name, `top-countries` gives the country code as
#     `country_name` (as the REST route did);
#   - a figure the REST answer declared `float` is a float, also when it is whole: the server writes a whole Float
#     as a JSON integer (`28`, `0`) where REST gave `28.0` and `0.0`.
#
# The `rule` filter is the one of the REST routes (cubepath-api `cdn_query.rule_names`): at most 20 entries as they
# come (400 otherwise, before an entry is checked or a rule looked up), the names of the system in lower case, as the
# log holds them, and every rule uuid has to be a rule of the zone (`check_rules`, 404 `Rule not found` otherwise)
# before any metric is read.

import re
import time

from ansible_collections.cubepathinc.cloud.plugins.module_utils.cubepath_graphql import (
    parse_datetime, rfc3339, snake_keys, sql_time,
)

METRICS = (
    'summary', 'requests', 'bandwidth', 'cache', 'status-codes', 'top-urls', 'top-countries', 'top-asn',
    'top-user-agents', 'blocked', 'pops', 'file-extensions',
)

# Filters of the REST routes (comma separated text) and the key of the GraphQL `CdnFilter` each one is.
_LIST_FILTERS = (
    ('host', 'hosts'), ('method', 'methods'), ('http_version', 'httpVersions'), ('tls_version', 'tlsVersions'),
    ('content_type', 'contentTypes'), ('pop', 'pops'), ('ja4', 'ja4s'),
)
_TEXT_FILTERS = (('path_prefix', 'pathPrefix'), ('client_ip', 'clientIp'), ('referer_host', 'refererHost'))
_STATUS_RANGES = {'2xx': (200, 300), '3xx': (300, 400), '4xx': (400, 500), '5xx': (500, 600)}
# The filters a route leaves out because they are its own breakdown (the REST routes ignored them).
_OMIT = {
    'status-codes': ('status', 'status_range'),
    'top-countries': ('country',),
    'top-asn': ('asn',),
    'pops': ('pop',),
    'blocked': ('status', 'status_range', 'cache_status'),
}
_WINDOW_KEYS = ('from', 'to')
# An entry of the `rule` filter: the uuid of a rule of the zone or the name of a protection of the system
# (cubepath-api `parse_rule_filter`, which checks the name in lower case).
_RULE_UUID = re.compile(r'^[0-9a-fA-F]{8}-?[0-9a-fA-F]{4}-?[0-9a-fA-F]{4}-?[0-9a-fA-F]{4}-?[0-9a-fA-F]{12}\Z')
_SYSTEM_RULE = re.compile(r'^[a-z0-9_]{1,64}\Z')
# The most entries the `rule` filter takes, counted as they come (cubepath-api `MAX_RULES`): REST refused a longer
# list with a 400 before it dropped a repeated entry or looked up any rule. GraphQL only caps the names once the uuids
# are expanded (80, a uuid counts four), so the collection checks the count itself.
MAX_RULES = 20
# The figures the REST answers declared `float` (cubepath-api api/cdn/schemas.py), per part of the answer.
_SUMMARY_FLOATS = ('cache_hit_rate', 'error_rate', 'cache_byte_hit_rate', 'error_4xx_rate', 'error_5xx_rate')
_PREVIOUS_FLOATS = ('cache_hit_rate', 'error_rate')
_DELTA_FLOATS = ('total_requests_pct', 'total_bandwidth_pct', 'cache_hit_rate_pp', 'error_rate_pp')

# One entry per metric: GraphQL field, the selection and the arguments it takes besides the window and the filter.
_SPEC = {
    'summary': ('cdnSummary', '', None),
    'requests': ('cdnRequests', 'ts value', 'intervalSeconds'),
    'bandwidth': ('cdnBandwidth', 'ts value', 'intervalSeconds'),
    'bandwidth-region': ('cdnBandwidthByRegion', 'region bandwidth requests', None),
    'cache': ('cdnCache', 'ts cacheStatus requests bytes', 'intervalSeconds'),
    'status-codes': ('cdnStatusCodes', 'status2xx status3xx status4xx status5xx blocked', None),
    'top-urls': ('cdnTopUrls', 'url requests bandwidth', 'limit'),
    'top-countries': ('cdnTopCountries', 'country requests bandwidth', 'limit'),
    'top-asn': ('cdnTopAsns', 'asn organization requests bandwidth', 'limit'),
    'top-user-agents': ('cdnTopUserAgents', 'userAgent requests', 'limit'),
    'blocked': ('cdnBlocked', 'reason requests', None),
    'pops': ('cdnPops', 'pop requests bandwidth cacheHitPct', None),
    'file-extensions': ('cdnFileExtensions', 'extension requests bandwidth', 'limit'),
}
_SUMMARY = (
    'totalRequests totalBandwidth cacheHitRate errorRate cacheHits cacheMisses cacheHitBytes cacheMissBytes '
    'cacheByteHitRate error4xxRate error5xxRate from to'
)
_SUMMARY_COMPARE = (
    ' previous { from to totalRequests totalBandwidth cacheHitRate errorRate }'
    ' delta { totalRequestsPct totalBandwidthPct cacheHitRatePp errorRatePp }'
)
_QUERY_NAME = {
    'cdnSummary': 'CdnMetricsSummary', 'cdnRequests': 'CdnMetricsRequests', 'cdnBandwidth': 'CdnMetricsBandwidthTime',
    'cdnBandwidthByRegion': 'CdnMetricsBandwidthRegion', 'cdnCache': 'CdnMetricsCache',
    'cdnStatusCodes': 'CdnMetricsStatusCodes', 'cdnTopUrls': 'CdnMetricsTopUrls',
    'cdnTopCountries': 'CdnMetricsTopCountries', 'cdnTopAsns': 'CdnMetricsTopAsn',
    'cdnTopUserAgents': 'CdnMetricsTopUserAgents', 'cdnBlocked': 'CdnMetricsBlocked', 'cdnPops': 'CdnMetricsPops',
    'cdnFileExtensions': 'CdnMetricsFileExtensions',
}
_DEFAULTS = {'intervalSeconds': 60, 'limit': 20}


class FilterError(Exception):
    pass


def _csv(value):
    if isinstance(value, (list, tuple)):
        items = [str(v) for v in value]
    else:
        items = str(value).split(',')
    return [i.strip() for i in items if i.strip()]


def _int_csv(value, name):
    try:
        return [int(i) for i in _csv(value)]
    except ValueError:
        raise FilterError('%s filter must be a CSV of integers' % name)


def _rules(value):
    """The entries of a `rule` filter as REST sent them on: in lower case, each once.

    The REST route lower-cased the names of the system; a uuid is the same rule in any case (its matcher names are
    lower case). More than MAX_RULES entries, a repeated one counting each time, raise FilterError with the text of
    the REST 400, before any entry is checked.
    """
    entries = _csv(value)
    if len(entries) > MAX_RULES:
        raise FilterError('The rule filter takes at most %d values' % MAX_RULES)
    out = []
    for entry in entries:
        entry = entry.lower()
        if entry not in out:
            out.append(entry)
    return out


def rule_uuids(filters):
    """The rule uuids of the `rule` filter, to look up in the zone before the metrics are read.

    None of them when an entry is neither a uuid nor a name of the system: REST refused that list (400) before it
    looked for any rule, and GraphQL refuses it the same way. A list over MAX_RULES raises FilterError (`_rules`).
    """
    value = (filters or {}).get('rule')
    entries = _rules(value) if value not in (None, '') else []
    if not all(_RULE_UUID.match(e) or _SYSTEM_RULE.match(e) for e in entries):
        return []
    return [e for e in entries if _RULE_UUID.match(e)]


def check_rules(api, zone_uuid, filters):
    """Fail as the REST routes did when a uuid of the `rule` filter is not a rule of the zone.

    REST answered 404 `Rule not found` for the uuid of a rule of another zone, where GraphQL reads the matcher names
    of any uuid and answers zeros. Each uuid is read once from the rule route of the zone, which answers that same
    404 (and its text in the language of the user); `api.get` ends the module with it. A list over MAX_RULES raises
    FilterError before any rule is read, as REST answered its 400 first.
    """
    for uuid in rule_uuids(filters):
        api.get('/cdn/zones/%s/rules/%s' % (zone_uuid, uuid))


def _float(value):
    """A GraphQL Float the REST answer gave as a float: `28` is `28.0`, null stays null."""
    return None if value is None else float(value)


def _floats(row, names):
    for name in names:
        if name in row:
            row[name] = _float(row[name])
    return row


def build_filter(filters, omit=()):
    """The `CdnFilter` input of the REST-style filters the module takes, or None when there is none."""
    out = {}
    values = dict((k, v) for k, v in (filters or {}).items() if v is not None and v != '' and k not in omit)
    if values.get('country') and _csv(values['country']):
        out['countries'] = [c.upper() for c in _csv(values['country'])]
    if values.get('asn') and _int_csv(values['asn'], 'asn'):
        out['asns'] = _int_csv(values['asn'], 'asn')
    if values.get('status') and _int_csv(values['status'], 'status'):
        # An explicit status wins over the range, as it did in the REST routes.
        out['statuses'] = _int_csv(values['status'], 'status')
    elif values.get('status_range'):
        bounds = _STATUS_RANGES.get(str(values['status_range']).lower())
        if not bounds:
            raise FilterError('status_range must be one of 2xx, 3xx, 4xx, 5xx')
        out['statusRange'] = {'min': bounds[0], 'max': bounds[1]}
    if values.get('cache_status'):
        out['cacheStatus'] = str(values['cache_status']).upper()
    if values.get('device_type'):
        out['deviceType'] = str(values['device_type']).upper()
    for rest_name, name in _TEXT_FILTERS:
        if values.get(rest_name):
            out[name] = str(values[rest_name])
    for rest_name, name in _LIST_FILTERS:
        if values.get(rest_name) and _csv(values[rest_name]):
            out[name] = _csv(values[rest_name])
    if values.get('rule') and _rules(values['rule']):
        out['rules'] = _rules(values['rule'])
    return out or None


def _window(minutes, filters):
    """(`from`, `to`) in Unix seconds of an absolute window given in the filters, or (None, None)."""
    out = []
    for key in _WINDOW_KEYS:
        value = (filters or {}).get(key)
        if value in (None, ''):
            out.append(None)
            continue
        parsed = parse_datetime(value)
        if parsed is None:
            raise FilterError('%s must be an ISO 8601 date or Unix seconds' % key)
        out.append(parsed[1] // 1000000)
    return out[0], out[1]


def build_request(metric, zone_uuid, minutes, filters, group_by=None):
    """The GraphQL query and variables for one metric. `metric` is one of METRICS."""
    filters = dict(filters or {})
    key = 'bandwidth-region' if metric == 'bandwidth' and (group_by or filters.get('group_by')) == 'region' else metric
    field, selection, extra = _SPEC[key]
    variables = {'zoneUuid': zone_uuid, 'minutes': minutes}
    declarations = ['$zoneUuid: ID!', '$minutes: Int!']
    arguments = ['zoneUuid: $zoneUuid', 'minutes: $minutes']

    start, end = _window(minutes, filters)
    if start is not None:
        variables['from'] = start
        declarations.append('$from: Timestamp')
        arguments.append('from: $from')
    if end is not None:
        variables['to'] = end
        declarations.append('$to: Timestamp')
        arguments.append('to: $to')
    if extra:
        declarations.append('$%s: Int! = %d' % (extra, _DEFAULTS[extra]))
        arguments.append('%s: $%s' % (extra, extra))
        rest_name = 'interval_seconds' if extra == 'intervalSeconds' else 'limit'
        if filters.get(rest_name) is not None:
            variables[extra] = int(filters[rest_name])
    cdn_filter = build_filter(filters, _OMIT.get(key, ()))
    if cdn_filter:
        variables['filter'] = cdn_filter
        declarations.append('$filter: CdnFilter')
        arguments.append('filter: $filter')
    compare = str(filters.get('compare') or '').lower() == 'previous_period' and key == 'summary'
    if compare:
        variables['compare'] = 'PREVIOUS_PERIOD'
        declarations.append('$compare: CdnCompare')
        arguments.append('compare: $compare')
    if key == 'summary':
        selection = _SUMMARY + (_SUMMARY_COMPARE if compare else '')
    body = '{ %s }' % selection
    query = 'query %s(%s) { %s(%s) %s }' % (_QUERY_NAME[field], ', '.join(declarations), field, ', '.join(arguments), body)
    return query, variables, field, key


def _round(value):
    return round(value, 2)


def _computed_window(minutes, now):
    """The window the server reads for the last `minutes`: it ends 30 seconds ago, on a 30 second mark."""
    end = int(now // 30) * 30 - 30
    return end - minutes * 60, end


def _minutes(start, end):
    """Length of the window [start, end) in minutes rounded up, 0 when it is empty (the REST `period_minutes`)."""
    return -(-max(int(end) - int(start), 0) // 60)


def _read_window(minutes, filters, now):
    """(`period_minutes`, `from`, `to`) of the window read, `from` and `to` in Unix seconds.

    With `from` in the filters it is that absolute window, as the server cuts it: `to` (now when there is none) is
    never later than 30 seconds ago, and its length is the minutes of the range rounded up. Otherwise it is the last
    `minutes` minutes.
    """
    start, end = _window(minutes, filters)
    if start is None:
        start, end = _computed_window(minutes, now)
        return minutes, start, end
    latest = int(now) - 30
    end = latest if end is None else min(end, latest)
    return _minutes(start, end), start, end


def _envelope(zone_uuid, domain, start, end):
    return {'zone_uuid': zone_uuid, 'domain': domain, 'from': rfc3339(start), 'to': rfc3339(end)}


def _cache(rows, start, end):
    buckets = {}
    for row in rows:
        status = row['cacheStatus']
        if status not in ('HIT', 'MISS'):
            # The REST route made no bucket for a row that is neither (an empty or `-` status).
            continue
        bucket = buckets.setdefault(sql_time(row['ts']), {'hits': 0, 'misses': 0, 'hit_bytes': 0, 'miss_bytes': 0})
        if status == 'HIT':
            bucket['hits'] += row['requests']
            bucket['hit_bytes'] += row.get('bytes') or 0
        else:
            bucket['misses'] += row['requests']
            bucket['miss_bytes'] += row.get('bytes') or 0
    hits = sum(b['hits'] for b in buckets.values())
    misses = sum(b['misses'] for b in buckets.values())
    hit_bytes = sum(b['hit_bytes'] for b in buckets.values())
    miss_bytes = sum(b['miss_bytes'] for b in buckets.values())
    total = hits + misses
    return {
        'from': rfc3339(start), 'to': rfc3339(end),
        'hits': hits, 'misses': misses,
        'hit_rate': _round(hits * 100.0 / total) if total > 0 else 0.0,
        'hit_bytes': hit_bytes, 'miss_bytes': miss_bytes,
        'byte_hit_rate': _round(hit_bytes * 100.0 / (hit_bytes + miss_bytes)) if hit_bytes + miss_bytes > 0 else 0.0,
        'data': [dict(timestamp=stamp, **values) for stamp, values in sorted(buckets.items())],
    }


def to_rest(key, data, zone_uuid, domain, minutes, filters, now=None):
    """The REST-shaped answer of one metric from the `data` of its GraphQL query."""
    field = _SPEC[key][0]
    rows = data[field]
    period, start, end = _read_window(minutes, filters, time.time() if now is None else now)
    if key == 'summary':
        summary = _floats(snake_keys(rows), _SUMMARY_FLOATS)
        if _window(minutes, filters)[0] is not None:
            # An absolute window: its length is the one of the window the server read, given in the answer.
            period = _minutes(summary['from'], summary['to'])
        out = dict(zone_uuid=zone_uuid, domain=domain, period_minutes=period)
        summary['from'] = rfc3339(summary['from'])
        summary['to'] = rfc3339(summary['to'])
        for name in ('previous', 'delta'):
            summary.setdefault(name, None)
        if summary['previous']:
            summary['previous']['from'] = rfc3339(summary['previous']['from'])
            summary['previous']['to'] = rfc3339(summary['previous']['to'])
            _floats(summary['previous'], _PREVIOUS_FLOATS)
        if summary['delta']:
            _floats(summary['delta'], _DELTA_FLOATS)
        return dict(out, **summary)
    if key == 'cache':
        return _cache(rows, start, end)
    if key == 'file-extensions':
        return {'from': rfc3339(start), 'to': rfc3339(end), 'data': [snake_keys(r) for r in rows]}
    out = _envelope(zone_uuid, domain, start, end)
    if key in ('requests', 'bandwidth'):
        interval = int((filters or {}).get('interval_seconds') or _DEFAULTS['intervalSeconds'])
        out['interval_seconds'] = interval
        if key == 'bandwidth':
            out['group_by'] = 'time'
        out['data'] = [{'timestamp': sql_time(r['ts']), 'value': _float(r['value'])} for r in rows]
        return out
    if key == 'bandwidth-region':
        out['group_by'] = 'region'
        out['data'] = [dict(r) for r in rows]
        return out
    # The breakdowns give the length of the window too; the series above never had it.
    out['period_minutes'] = period
    if key == 'status-codes':
        out.update(snake_keys(rows))
        return out
    if key == 'top-countries':
        out['data'] = [{'country_code': r['country'], 'country_name': r['country'], 'requests': r['requests'],
                        'bandwidth': r['bandwidth']} for r in rows]
    elif key == 'top-asn':
        out['data'] = [{'asn': r['asn'], 'asn_name': r['organization'] or 'AS%s' % r['asn'],
                        'requests': r['requests'], 'bandwidth': r['bandwidth']} for r in rows]
    elif key == 'top-user-agents':
        out['data'] = [{'user_agent': r['userAgent'], 'requests': r['requests']} for r in rows]
    elif key == 'blocked':
        out['data'] = [{'reason': r['reason'], 'requests': r['requests']} for r in rows]
    elif key == 'pops':
        out['data'] = [_floats(snake_keys(r), ('cache_hit_pct',)) for r in rows]
    else:
        out['data'] = [snake_keys(r) for r in rows]
    return out


def fetch(api, zone_uuid, domain, metric, minutes, filters=None, now=None):
    """One metric of a zone, REST-shaped. Raises FilterError for a filter the REST route refused with a 400."""
    filters = filters or {}
    query, variables, _field, key = build_request(metric, zone_uuid, minutes, filters)
    data = api.graphql(query, variables)
    return to_rest(key, data, zone_uuid, domain, minutes, filters, now)
