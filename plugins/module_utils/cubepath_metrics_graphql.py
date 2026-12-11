# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)
from __future__ import absolute_import, division, print_function
__metaclass__ = type

# Kubernetes cluster and node metrics, and the Object Storage usage of a month, read from the public GraphQL
# schema and given back in the shape of the REST routes they replace (`/kubernetes/{uuid}/metrics`,
# `/kubernetes/{uuid}/nodes/{name}/metrics` and `/object-storage/usage`), so the output of `kubernetes_info`
# and `object_storage_info` does not change.

import time

from ansible_collections.cubepathinc.cloud.plugins.module_utils.cubepath_graphql import snake_keys

TIME_RANGES = {
    '1h': 'H1', '3h': 'H3', '6h': 'H6', '12h': 'H12', '24h': 'H24', '3d': 'D3', '7d': 'D7', '30d': 'D30',
}
# The series of a node's VPS the REST route returned, under a `vps_` prefix.
VPS_METRICS = ('cpu_usage', 'disk_read_usage', 'disk_write_usage', 'network_receive_usage',
               'network_transmit_usage', 'memory_usage')
VPS_ENUM = ('CPU_USAGE', 'DISK_READ', 'DISK_WRITE', 'NETWORK_RECEIVE', 'NETWORK_TRANSMIT', 'MEMORY_USAGE')

CLUSTER_METRICS_QUERY = '''query KubernetesMetrics($uuid: ID!, $range: TimeRange!) {
  kubernetesCluster(uuid: $uuid) {
    metrics(range: $range) { start end step series { name unit points { ts value } } }
  }
}'''
NODE_METRICS_QUERY = '''query KubernetesNodeMetrics($uuid: ID!, $range: TimeRange!, $vps: [VPSMetric!]) {
  kubernetesCluster(uuid: $uuid) {
    nodes {
      name
      allocatable { cpuM }
      metrics(range: $range) { start end step series { name unit points { ts value } } }
      vps { metrics(range: $range, metrics: $vps) { series { name unit points { ts value } } } }
    }
  }
}'''
USAGE_QUERY = '''query ObjectStorageUsage($period: String, $projectId: ID, $tier: String, $tag: [String!]) {
  objectStorageUsage(period: $period, projectId: $projectId, tier: $tier, tag: $tag) {
    period since until metricsAvailable totalCost projectedCost availableMonths
    tiers {
      tier { uuid slug name media }
      storageGibHours storageGibMonth egressBytes cdnBytes classARequests classBRequests classBCdnRequests
      replicationEgressBytes cost projectedCost
      freeTier {
        storageGbMonth { included used }
        egressGb { included used }
        requests { included used }
      }
    }
    buckets {
      uuid name status projectId tierUuid storageGibHours storageGibMonth egressBytes cdnBytes classARequests
      classBRequests classBCdnRequests replicationEgressBytes cost tags { key value }
    }
  }
}'''


class NodeNotFound(Exception):
    pass


class MissingAllocatable(Exception):
    pass


def _series(result):
    """name -> [[ts, value], ...] of a GraphQL MetricsResult."""
    return dict((s['name'], [[p['ts'], p['value']] for p in s['points']]) for s in result['series'])


def cluster_metrics(api, cluster_uuid, time_range):
    data = api.graphql(CLUSTER_METRICS_QUERY, {'uuid': cluster_uuid, 'range': TIME_RANGES[time_range]})
    result = data['kubernetesCluster']['metrics']
    return {'start': result['start'], 'end': result['end'], 'step': result['step'], 'metrics': _series(result)}


def node_metrics(api, cluster_uuid, node_name, time_range):
    """The kubelet series of a node (ready, cpu_m, mem_bytes) and the series of its VPS under `vps_*` names.

    GraphQL gives the CPU as a ratio of the allocatable CPU; the REST series was in millicores, so it is
    multiplied back by the node's allocatable millicores.
    """
    data = api.graphql(NODE_METRICS_QUERY, {'uuid': cluster_uuid, 'range': TIME_RANGES[time_range], 'vps': list(VPS_ENUM)})
    node = next((n for n in data['kubernetesCluster']['nodes'] if n['name'] == node_name), None)
    if node is None:
        raise NodeNotFound(node_name)
    result = node['metrics']
    kubelet = _series(result)
    metrics = {}
    if 'ready' in kubelet:
        metrics['ready'] = kubelet['ready']
    if 'cpu_usage' in kubelet:
        allocatable = (node.get('allocatable') or {}).get('cpuM')
        if kubelet['cpu_usage'] and not allocatable:
            raise MissingAllocatable(node_name)
        metrics['cpu_m'] = [[ts, round(value * allocatable, 3)] for ts, value in kubelet['cpu_usage']]
    if 'memory_usage' in kubelet:
        metrics['mem_bytes'] = kubelet['memory_usage']
    vps = _series(node['vps']['metrics']) if node.get('vps') else {}
    for name in VPS_METRICS:
        metrics['vps_%s' % name] = vps.get(name, [])
    return {'start': result['start'], 'end': result['end'], 'step': result['step'], 'metrics': metrics}


def _iso_seconds(stamp):
    return time.strftime('%Y-%m-%dT%H:%M:%S', time.gmtime(int(stamp)))


def usage_variables(period, project_id, tier, tags):
    variables = {}
    if period:
        variables['period'] = period
    if project_id is not None:
        variables['projectId'] = str(project_id)
    if tier:
        variables['tier'] = tier
    if tags:
        variables['tag'] = list(tags)
    return variables


def usage_to_rest(report):
    out = snake_keys(report)
    out['since'] = _iso_seconds(report['since'])
    out['until'] = _iso_seconds(report['until'])
    for bucket in out['buckets']:
        if bucket.get('project_id') is not None:
            bucket['project_id'] = int(bucket['project_id'])
        bucket['tags'] = dict((t['key'], t['value']) for t in bucket.get('tags') or [])
    return out


def usage(api, period=None, project_id=None, tier=None, tags=None):
    """The usage of a month; `tags` is the repeated tag filter (`key` or `key=value`)."""
    data = api.graphql(USAGE_QUERY, usage_variables(period, project_id, tier, tags))
    return usage_to_rest(data['objectStorageUsage'])
