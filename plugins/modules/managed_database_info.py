#!/usr/bin/python
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)
from __future__ import absolute_import, division, print_function
__metaclass__ = type

DOCUMENTATION = r'''
module: managed_database_info
short_description: Get Managed Database information from CubePath Cloud
description:
    - List managed databases, the engines and the plan catalog, or read one database in detail with its logical
      databases, users, configuration, connection credentials and metrics.
    - The C(engine_version), C(health), C(metrics_available) and C(nodes) of RV(managed_database) and the C(metrics)
      are read from the public GraphQL API (same keys and output as the REST routes had; the inventory stays REST).
    - If the GraphQL read of those four keys fails, the task warns and keeps the ones of the REST detail, so reading
      the credentials, users, databases or configuration never depends on GraphQL.
version_added: "1.5.0"
author: CubePath (@cubepath)
extends_documentation_fragment:
    - cubepathinc.cloud.cubepath
options:
    managed_database:
        description:
            - Name or UUID of one managed database, returned in detail as RV(managed_database).
            - Required for every I(gather) item except C(plans) and C(engines).
        type: str
    gather:
        description:
            - Extra information to return.
            - C(credentials) returns the admin user and password and every address a client connects to
              (C(endpoints)) with the client settings that are not an address (C(connection_options)), and is
              only available while the database is active. For Apache Kafka it also has C(schema_registry_url),
              the https URL of the Schema Registry (same user and password, HTTP Basic), and C(null) for the other
              engines.
            - C(engines) returns the engines with their versions, numbers of nodes and features.
        type: list
        elements: str
        default: []
        choices: [plans, engines, databases, users, topics, acls, config, credentials, metrics]
    engine:
        description: Only plans of this engine.
        type: str
        choices: [mysql, postgresql, valkey, clickhouse, kafka]
    metrics:
        description:
            - Names of the series to return with C(metrics) in I(gather). All the default ones of the engine if omitted.
            - The names are those of the engine, the server refuses the ones it does not know with a 400.
            - Series of every engine are C(cpu), C(memory), C(disk_read), C(disk_write), C(network_receive) and
              C(network_transmit), and also (on request) C(disk_space_used), C(disk_space_total), C(disk_space_usage),
              C(memory_real_used), C(memory_real_total), C(memory_real_usage) and C(oom_kills).
            - Clusters of several nodes of MySQL, PostgreSQL and Valkey add C(replication_lag_seconds),
              C(replication_lag_bytes) and C(quorum).
            - The engine series are for example C(selects), C(queries) and C(inserts) on ClickHouse, C(topics),
              C(lag_max) and C(lag_total) on Kafka, and the connections of the engine on the others.
        type: list
        elements: str
    time_range:
        description:
            - Time range of the metrics, one of C(1h), C(3h), C(6h), C(12h), C(24h), C(3d), C(7d) or C(30d).
            - Another value fails the module before any request.
        type: str
        default: 1h
'''

EXAMPLES = r'''
- name: List managed databases and MySQL plans
  cubepathinc.cloud.managed_database_info:
    api_token: "{{ cubepath_token }}"
    gather: [plans]
    engine: mysql
  register: dbs

- name: Topics and rules of a Kafka database
  cubepathinc.cloud.managed_database_info:
    api_token: "{{ cubepath_token }}"
    managed_database: events
    gather: [topics, acls]
  register: kafka

- name: Connection details of one database
  cubepathinc.cloud.managed_database_info:
    api_token: "{{ cubepath_token }}"
    managed_database: app-db
    gather: [credentials, databases, users]
  register: app_db
  no_log: true
'''

RETURN = r'''
managed_databases:
    description: Managed databases of the organization.
    type: list
    elements: dict
    returned: always
managed_database:
    description: Detail of the database given in I(managed_database).
    type: dict
    returned: when I(managed_database) is set
engines:
    description: Engines with their versions, numbers of nodes, endpoints and features.
    type: list
    elements: dict
    returned: when C(engines) is in I(gather)
plans:
    description: Plans grouped by location, each with its per-node size and hourly price.
    type: list
    elements: dict
    returned: when C(plans) is in I(gather)
databases:
    description: Logical databases of the managed database.
    type: list
    elements: dict
    returned: when C(databases) is in I(gather)
users:
    description: Database users of the managed database (passwords are never listed).
    type: list
    elements: dict
    returned: when C(users) is in I(gather)
topics:
    description: Topics of an Apache Kafka managed database.
    type: list
    elements: dict
    returned: when C(topics) is in I(gather)
acls:
    description: Access rules of an Apache Kafka managed database.
    type: list
    elements: dict
    returned: when C(acls) is in I(gather)
config:
    description: Tunable configuration parameters of the engine with their type, bounds and default.
    type: dict
    returned: when C(config) is in I(gather)
credentials:
    description:
      - Admin connection details (C(host), C(port), C(username), C(password), C(uri), C(endpoints), C(connection_options)
        and C(schema_registry_url), the https URL of the Schema Registry of an Apache Kafka database, C(null) otherwise).
    type: dict
    returned: when C(credentials) is in I(gather)
metrics:
    description: Time series as lists of C([timestamp, value]) pairs, with C(start) and C(end).
    type: dict
    returned: when C(metrics) is in I(gather)
'''

from ansible.module_utils.basic import AnsibleModule
from ansible_collections.cubepathinc.cloud.plugins.module_utils.cubepath_api import (
    CubePathAPI, CubePathAPIError, cubepath_argument_spec,
)
from ansible_collections.cubepathinc.cloud.plugins.module_utils.cubepath_common import as_list
from ansible_collections.cubepathinc.cloud.plugins.module_utils import cubepath_metrics_graphql
from ansible_collections.cubepathinc.cloud.plugins.module_utils.cubepath_managed_database import list_instances, list_plans


def main():
    argument_spec = cubepath_argument_spec()
    argument_spec.update(
        managed_database=dict(type='str'),
        gather=dict(type='list', elements='str', default=[],
                    choices=['plans', 'engines', 'databases', 'users', 'topics', 'acls', 'config',
                             'credentials', 'metrics']),
        engine=dict(type='str', choices=['mysql', 'postgresql', 'valkey', 'clickhouse', 'kafka']),
        metrics=dict(type='list', elements='str'),
        time_range=dict(type='str', default='1h'),
    )
    module = AnsibleModule(argument_spec=argument_spec, supports_check_mode=True)

    api = CubePathAPI(module)
    gather = module.params['gather']
    instances = list_instances(api)
    result = {'changed': False, 'managed_databases': instances}

    if 'plans' in gather:
        result['plans'] = list_plans(api, module.params.get('engine'))

    if 'engines' in gather:
        result['engines'] = as_list(api.get('/managed-databases/engines'))

    ref = module.params.get('managed_database')
    per_instance = [g for g in gather if g not in ('plans', 'engines')]
    if per_instance and not ref:
        module.fail_json(msg='managed_database is required to gather %s' % ', '.join(per_instance))
    if ref:
        match = next((m for m in instances if ref in (m.get('name'), m.get('uuid'))), None)
        if match is None:
            module.fail_json(msg='Managed database %s not found' % ref)
        base = '/managed-databases/%s' % match['uuid']
        # The blocks of the metrics store are read from GraphQL and put over the detail, where REST had them. A
        # failed GraphQL read keeps the blocks of the REST detail: the rest of the task does not depend on it.
        detail = api.get(base)
        try:
            detail.update(cubepath_metrics_graphql.managed_database_state(api, match['uuid'], soft=True))
        except cubepath_metrics_graphql.DatabaseNotFound:
            module.warn('engine_version, health, metrics_available and nodes: the GraphQL API does not know managed '
                        'database %s; they are those of the REST detail' % match['uuid'])
        except CubePathAPIError as e:
            module.warn('engine_version, health, metrics_available and nodes were not read from the GraphQL API (%s); '
                        'they are those of the REST detail' % e.msg)
        result['managed_database'] = detail
        if 'databases' in gather:
            result['databases'] = api.get('%s/databases' % base)
        if 'users' in gather:
            result['users'] = api.get('%s/users' % base)
        if 'topics' in gather:
            result['topics'] = api.get('%s/topics' % base)
        if 'acls' in gather:
            result['acls'] = api.get('%s/acls' % base)
        if 'config' in gather:
            result['config'] = api.get('%s/config' % base)
        if 'credentials' in gather:
            credentials = api.get('%s/credentials' % base)
            credentials['schema_registry_url'] = next(
                ('https://%s:%s' % (e['host'], e['port']) for e in credentials.get('endpoints') or []
                 if e.get('role') == 'schema_registry'), None)
            result['credentials'] = credentials
        if 'metrics' in gather:
            try:
                result['metrics'] = cubepath_metrics_graphql.managed_database_metrics(
                    api, match['uuid'], module.params['time_range'], module.params.get('metrics'))
            except cubepath_metrics_graphql.UnsupportedRange:
                module.fail_json(msg='time_range must be one of %s, got %s'
                                 % (', '.join(sorted(cubepath_metrics_graphql.TIME_RANGES)), module.params['time_range']))
            except cubepath_metrics_graphql.DatabaseNotFound:
                module.fail_json(msg='API request failed: GET %s/metrics - Managed database not found' % base)

    module.exit_json(**result)


if __name__ == '__main__':
    main()
