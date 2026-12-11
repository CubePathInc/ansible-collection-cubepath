# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)
from __future__ import absolute_import, division, print_function
__metaclass__ = type

# DDoS traffic captures and statistics, read from the public GraphQL schema (ddosTrafficCapture and
# ddosTrafficStats) and given back in the shape of the REST routes `/ddos-mitigation/traffic-capture` and
# `/ddos-mitigation/traffic-capture/stats`, so the output of `ddos_traffic_info` does not change.
#
# The REST routes already worked on these two fields on the server; what they did after reading them is done
# here: the exact edges of the window (GraphQL counts whole seconds), the empty answer of a port list that
# holds no valid port, the `action` of a packet, the joined buckets with their per-second rates and the totals.

from ansible_collections.cubepathinc.cloud.plugins.module_utils.cubepath_graphql import iso_utc, parse_datetime

MAX_PORT = 65535
INTERVAL_SECONDS = {'10s': 10, '30s': 30, '1m': 60, '5m': 300, '15m': 900, '1h': 3600}
INTERVAL_ENUM = {'10s': 'S10', '30s': 'S30', '1m': 'M1', '5m': 'M5', '15m': 'M15', '1h': 'H1'}

CAPTURE_QUERY = '''query DdosTrafficCapture($filter: DdosCaptureFilter!) {
  ddosTrafficCapture(filter: $filter) {
    tsUs node srcIp dstIp srcCountry srcPort dstPort protocol mitigationName isDrop packetLen ttl sampleRate
    tcpFlags icmpType icmpCode payloadLen payload
  }
}'''
STATS_QUERY = '''query DdosTrafficStats($filter: DdosStatsFilter!) {
  ddosTrafficStats(filter: $filter) {
    intervalSeconds
    scrubber { ts passCount dropCount passBytes dropBytes }
    edge { ts totalCount totalBytes }
  }
}'''

_LISTS = (
    ('include_src_ips', 'includeSrcIps', False), ('exclude_src_ips', 'excludeSrcIps', False),
    ('include_protocols', 'includeProtocols', True), ('exclude_protocols', 'excludeProtocols', True),
    ('include_actions', 'includeActions', True), ('exclude_actions', 'excludeActions', True),
    ('include_tcp_flags', 'includeTcpFlags', True), ('exclude_tcp_flags', 'excludeTcpFlags', True),
)
_PORTS = (
    ('include_src_ports', 'includeSrcPorts', True), ('exclude_src_ports', 'excludeSrcPorts', False),
    ('include_dst_ports', 'includeDstPorts', True), ('exclude_dst_ports', 'excludeDstPorts', False),
)
_SCALARS = (
    ('min_src_port', 'minSrcPort'), ('max_src_port', 'maxSrcPort'), ('min_dst_port', 'minDstPort'),
    ('max_dst_port', 'maxDstPort'), ('min_packet_len', 'minPacketLen'), ('max_packet_len', 'maxPacketLen'),
    ('min_ttl', 'minTtl'), ('max_ttl', 'maxTtl'), ('has_payload', 'hasPayload'),
)
DEFAULT_LIMIT = 20000


class WindowError(Exception):
    pass


def _window(start_time, end_time):
    """(text, Unix microseconds) of both ends, as the REST routes read a datetime."""
    start, end = parse_datetime(start_time), parse_datetime(end_time)
    if start is None or end is None:
        raise WindowError('start_time and end_time must be ISO 8601 dates and times')
    return start, end


def _floor(micros):
    return micros // 1000000


def _ceil(micros):
    return -(-micros // 1000000)


def _ports(values):
    """A port outside 0 to 65535 matched nothing: it goes, a repeat means nothing."""
    return list(dict.fromkeys(int(p) for p in values if 0 <= int(p) <= MAX_PORT))


def capture_filter(destination_ip, start_time, end_time, filters):
    """(`DdosCaptureFilter` variables, answer-is-empty, start text, end text, low us, high us)."""
    (start_text, start), (end_text, end) = _window(start_time, end_time)
    filters = filters or {}
    limit = filters.get('limit')
    out = {
        'startTime': _floor(start), 'endTime': _ceil(end), 'destinationIp': destination_ip,
        'limit': DEFAULT_LIMIT if limit is None else int(limit),
    }
    empty = False
    for name, key, upper in _LISTS:
        values = filters.get(name)
        if values:
            out[key] = [str(v).upper() if upper else str(v) for v in values]
    for name, key, include in _PORTS:
        values = filters.get(name)
        if not values:
            continue
        kept = _ports(values)
        if kept:
            out[key] = kept
        elif include:
            empty = True
    for name, key in _SCALARS:
        if filters.get(name) is not None:
            out[key] = filters[name]
    return out, empty, start_text, end_text, start, end


def capture_to_rest(rows, start_text, end_text, low, high):
    logs = []
    for packet in rows:
        if not low <= int(packet['tsUs']) <= high:
            continue
        stamp = int(packet['tsUs'])
        logs.append({
            'timestamp': iso_utc(stamp // 1000000, stamp % 1000000),
            'node': packet.get('node'),
            'src_ip': packet['srcIp'],
            'dst_ip': packet['dstIp'],
            'src_port': packet['srcPort'],
            'dst_port': packet['dstPort'],
            'protocol': packet['protocol'],
            'action': 'DROP' if packet.get('isDrop') else 'PASS',
            'mitigation_name': packet.get('mitigationName'),
            'is_drop': bool(packet.get('isDrop')),
            'packet_len': packet['packetLen'],
            'ttl': packet['ttl'],
            'sample_rate': packet.get('sampleRate'),
            'tcp_flags': packet.get('tcpFlags') or None,
            'icmp_type': packet.get('icmpType') or None,
            'icmp_code': packet.get('icmpCode') or None,
            'src_country': packet.get('srcCountry') or None,
            'payload_len': packet.get('payloadLen') or None,
            'payload': packet.get('payload') or None,
        })
    return {'start_time': start_text, 'end_time': end_text, 'total_logs': len(logs), 'logs': logs}


def capture(api, destination_ip, start_time, end_time, filters=None):
    variables, empty, start_text, end_text, low, high = capture_filter(destination_ip, start_time, end_time, filters)
    if empty:
        # A list of ports to include with none in range matched nothing: read one row (the ownership of the
        # destination is still answered by the server) and return none.
        variables['limit'] = 1
    data = api.graphql(CAPTURE_QUERY, {'filter': variables})
    rows = [] if empty else data['ddosTrafficCapture']
    return capture_to_rest(rows, start_text, end_text, low, high)


def _bucket_key(stamp):
    return iso_utc(stamp)


def merge_buckets(scrubber, edge, interval_seconds):
    """Join the scrubbers' buckets and the edge's by time, oldest first (edge None: it could not be read)."""
    xdp = dict((_bucket_key(r['ts']), r) for r in scrubber)
    seen = None if edge is None else dict((_bucket_key(r['ts']), r) for r in edge)
    buckets = []
    for key in sorted(set(xdp) | set(seen or ())):
        row = xdp.get(key, {})
        pass_count, drop_count = int(row.get('passCount') or 0), int(row.get('dropCount') or 0)
        pass_bytes, drop_bytes = int(row.get('passBytes') or 0), int(row.get('dropBytes') or 0)
        if seen is None:
            total_count = total_bytes = None
            dropped_count, dropped_bytes = drop_count, drop_bytes
        else:
            edge_row = seen.get(key, {})
            total_count, total_bytes = int(edge_row.get('totalCount') or 0), int(edge_row.get('totalBytes') or 0)
            dropped_count = max(total_count - pass_count, drop_count)
            dropped_bytes = max(total_bytes - pass_bytes, drop_bytes)
        buckets.append({
            'timestamp': key,
            'pass_count': pass_count,
            'drop_count': drop_count,
            'pass_bytes': pass_bytes,
            'drop_bytes': drop_bytes,
            'pass_pps': round(pass_count / float(interval_seconds), 2),
            'drop_pps': round(drop_count / float(interval_seconds), 2),
            'pass_bps': round(pass_bytes * 8 / float(interval_seconds), 2),
            'drop_bps': round(drop_bytes * 8 / float(interval_seconds), 2),
            'total_count': total_count,
            'total_bytes': total_bytes,
            'total_pps': None if total_count is None else round(total_count / float(interval_seconds), 2),
            'total_bps': None if total_bytes is None else round(total_bytes * 8 / float(interval_seconds), 2),
            'dropped_count': dropped_count,
            'dropped_bytes': dropped_bytes,
            'dropped_pps': round(dropped_count / float(interval_seconds), 2),
            'dropped_bps': round(dropped_bytes * 8 / float(interval_seconds), 2),
        })
    return buckets


def stats_variables(start_time, end_time, destination_ips, interval):
    (start_text, start), (end_text, end) = _window(start_time, end_time)
    variables = {'startTime': _floor(start), 'endTime': _ceil(end), 'interval': INTERVAL_ENUM[interval]}
    if destination_ips:
        variables['destinationIps'] = list(destination_ips)
    return variables, start_text, end_text


def stats_to_rest(result, start_text, end_text, interval):
    edge = result.get('edge')
    buckets = merge_buckets(result.get('scrubber') or [], edge, INTERVAL_SECONDS[interval])
    return {
        'start_time': start_text,
        'end_time': end_text,
        'interval': interval,
        'total_pass': sum(b['pass_count'] for b in buckets),
        'total_drop': sum(b['drop_count'] for b in buckets),
        'total_packets': None if edge is None else sum(b['total_count'] or 0 for b in buckets),
        'dropped_packets': sum(b['dropped_count'] for b in buckets),
        'edge_available': edge is not None,
        'buckets': buckets,
    }


def stats(api, start_time, end_time, destination_ips, interval):
    variables, start_text, end_text = stats_variables(start_time, end_time, destination_ips, interval)
    data = api.graphql(STATS_QUERY, {'filter': variables})
    return stats_to_rest(data['ddosTrafficStats'], start_text, end_text, interval)
