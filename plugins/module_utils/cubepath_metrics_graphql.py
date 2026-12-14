# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)
from __future__ import absolute_import, division, print_function
__metaclass__ = type

# Kubernetes cluster and node metrics, and the Object Storage usage of a month, read from the public GraphQL
# schema and given back in the shape of the REST routes they replace (`/kubernetes/{uuid}/metrics`,
# `/kubernetes/{uuid}/nodes/{name}/metrics` and `/object-storage/usage`), so the output of `kubernetes_info`
# and `object_storage_info` does not change. The metrics of a managed database (`/managed-databases/{uuid}/metrics`)
# and the blocks `engine_version`, `health`, `metrics_available` and `nodes` of its detail are read the same way
# from `ManagedDatabase`, for `managed_database_info`.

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


MDB_METRICS_QUERY = '''query ManagedDatabaseMetrics($uuid: ID!, $range: TimeRange!, $metrics: [String!]) {
  managedDatabase(uuid: $uuid) {
    metrics(range: $range, metrics: $metrics) { start end step series { name unit points { ts value } } }
  }
}'''
MDB_STATE_QUERY = '''query ManagedDatabaseState($uuid: ID!) {
  managedDatabase(uuid: $uuid) {
    engineVersion
    metricsAvailable
    health {
      polledAt up role version uptimeS connections maxConnections threadsRunning dataBytes latencyMs errorKind nodesTotal nodesUp
      details {
        idleInTx lockWaiters longestTxS xidAge walArchiveReady slotRetainedBytes lastArchivedTs memoryUsed memoryMax
        blockedClients keys connectedReplicas rdbChanges rdbLastSaveTs rdbBgsaveOk aofWriteOk masterLinkOk
        queriesRunning mergesRunning maxPartsPerPartition memoryTracking memoryResident topics partitions groups
        lagMax lagTotal logBytes
      }
    }
    nodes { ordinal status version role up replicationState lagSeconds lagBytes polledAt }
  }
}'''


class NodeNotFound(Exception):
    pass


class DatabaseNotFound(Exception):
    pass


class UnsupportedRange(Exception):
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


def mdb_variables(uuid, time_range, names):
    if time_range not in TIME_RANGES:
        raise UnsupportedRange(time_range)
    variables = {'uuid': uuid, 'range': TIME_RANGES[time_range]}
    if names:
        variables['metrics'] = list(names)
    return variables


def managed_database_metrics(api, uuid, time_range, names=None):
    """The series of a managed database as `/managed-databases/{uuid}/metrics` gave them."""
    data = api.graphql(MDB_METRICS_QUERY, mdb_variables(uuid, time_range or '1h', names))
    if not data.get('managedDatabase'):
        raise DatabaseNotFound(uuid)
    result = data['managedDatabase']['metrics']
    return {'start': result['start'], 'end': result['end'], 'step': result['step'], 'metrics': _series(result)}


def mdb_state_to_rest(database):
    """engine_version, health, metrics_available and nodes in the shape of the detail route.

    `details` is a dict of the keys the engine has: the null ones of the flat GraphQL type are left out.
    """
    health = None
    if database.get('health'):
        health = snake_keys(dict((k, v) for k, v in database['health'].items() if k != 'details'))
        details = database['health'].get('details')
        health['details'] = (
            dict((k, v) for k, v in snake_keys(details).items() if v is not None) if details is not None else None)
    return {
        'engine_version': database.get('engineVersion'),
        'health': health,
        'metrics_available': database.get('metricsAvailable', True),
        'nodes': [snake_keys(n) for n in database.get('nodes') or []],
    }


def managed_database_state(api, uuid, soft=False):
    """engine_version, health, metrics_available and nodes of a managed database, with the keys of the REST detail.

    With `soft`, a failed read raises CubePathAPIError (api.try_graphql) instead of ending the module."""
    data = (api.try_graphql if soft else api.graphql)(MDB_STATE_QUERY, {'uuid': uuid})
    if not data.get('managedDatabase'):
        raise DatabaseNotFound(uuid)
    return mdb_state_to_rest(data['managedDatabase'])
