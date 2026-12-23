#!/usr/bin/python
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)
from __future__ import absolute_import, division, print_function
__metaclass__ = type

DOCUMENTATION = r'''
module: managed_database
short_description: Manage Managed Databases on CubePath Cloud
description:
    - Create, update, scale or delete fully managed MySQL, PostgreSQL, Valkey, ClickHouse and Apache Kafka databases on CubePath Cloud.
    - The module finds an existing database by I(name), which is unique in the organization.
    - Provisioning and scaling are asynchronous. By default the module waits until the database is
      C(active), or gone when I(state=absent).
    - On an existing database, I(label), the backup policy, I(allowed_cidrs), I(allowed_cidr_lists) and I(protected) are updated in place, and a
      different I(replicas) or I(plan) scales it (one change at a time, waiting in between).
      I(engine), I(version) and I(topology) cannot be changed after creation.
version_added: "1.5.0"
author: CubePath (@cubepath)
extends_documentation_fragment:
    - cubepathinc.cloud.cubepath
options:
    state:
        description: Desired state of the managed database.
        type: str
        default: present
        choices: [present, absent]
    name:
        description:
            - Name of the managed database, 2 to 60 lowercase letters, numbers and hyphens.
        type: str
        required: true
    project_id:
        description: Project the database is created in. Required to create it.
        type: int
    engine:
        description: Database engine. Required to create the database.
        type: str
        choices: [mysql, postgresql, valkey, clickhouse, kafka]
    version:
        description:
            - Engine version, for example C(8.0.39) for MySQL. Required to create the database.
            - The available versions are listed in the error returned for an unknown version.
        type: str
    plan:
        description:
            - Plan name (for example C(mysql.micro)) or UUID. Required to create the database.
            - The plan sets the size of every node and the location the database is deployed in.
            - On an existing database, a different plan scales it vertically.
        type: str
    location:
        description:
            - Location of the plan, for example C(eu-bcn-1).
            - Only needed when the plan name exists in more than one location.
        type: str
    replicas:
        description:
            - Number of nodes. Defaults to the API default (3) on create.
            - The engine sets the numbers of nodes it accepts (list them with M(cubepathinc.cloud.managed_database_info)
              and C(engines)) and the plan sets the maximum.
            - On an existing database, a different value scales it horizontally.
        type: int
    topology:
        description: Cluster topology. Defaults per engine (C(mgr) for MySQL, C(replication) otherwise).
        type: str
    label:
        description: Free-form label.
        type: str
    backup_hour_utc:
        description:
            - Hour of the day (UTC, 0 to 23) the daily full backup starts. When omitted on create the API picks an hour.
            - Backups are always on, so there is nothing to enable or disable.
        type: int
    backup_retention_days:
        description:
            - Days to keep the backups, 1 to 30 (1 to 25 for ClickHouse and Kafka). The API default is 7.
        type: int
    allowed_cidrs:
        description:
            - Networks that can connect to the database, IPv4 or IPv6 CIDR, at most 256. Private, loopback, link-local
              and carrier-grade NAT ranges are refused.
            - It must not be empty, unless the database is restricted by I(allowed_cidr_lists) too. To open the database
              to any address use I(open_to_any_address). Not changed when omitted.
            - The networks the database accepts are these ones plus the entries of I(allowed_cidr_lists); the API limit of
              256 applies to the whole set.
        type: list
        elements: str
    allowed_cidr_lists:
        description:
            - UUIDs of Managed Lists of kind C(ip) of the organization (at most 10) whose entries are also allowed to
              connect to the database. Editing a list updates the database that uses it.
            - Every entry of a list must follow the rules of I(allowed_cidrs). Not changed when omitted. An empty list
              removes the lists; it is refused when the database would be left without any allowed network, use
              I(open_to_any_address) for that.
        type: list
        elements: str
        version_added: "2.5.0"
    open_to_any_address:
        description:
            - When C(true) the database accepts connections from any address (the I(allowed_cidrs) are removed).
            - Not changed when omitted or C(false). It cannot be combined with I(allowed_cidrs) or I(allowed_cidr_lists).
        type: bool
        version_added: "2.1.0"
    confirm_data_redundancy_loss:
        description:
            - Needed to lower I(replicas) of an engine that keeps topics, Apache Kafka, because every topic is left
              with a single copy of its data.
        type: bool
        default: false
    protected:
        description:
            - Deletion protection. A protected database cannot be deleted.
            - With I(state=absent), C(false) disables protection before deleting.
        type: bool
    wait:
        description: Wait until the database is C(active), or deleted when I(state=absent).
        type: bool
        default: true
    wait_timeout:
        description: Seconds to wait when I(wait=true).
        type: int
        default: 3600
notes:
    - The organization can run up to 5 managed databases and create one at a time. With I(wait=true) a
      create that finds the platform busy is retried until I(wait_timeout); with I(wait=false) it fails.
'''

EXAMPLES = r'''
- name: Create a 3 node MySQL database
  cubepathinc.cloud.managed_database:
    api_token: "{{ cubepath_token }}"
    name: app-db
    project_id: 12
    engine: mysql
    version: "8.0.39"
    plan: mysql.micro
    location: eu-bcn-1
    replicas: 3
    backup_hour_utc: 3
    backup_retention_days: 14
    protected: true
  register: db

- name: Create a ClickHouse database reachable only from the office
  cubepathinc.cloud.managed_database:
    api_token: "{{ cubepath_token }}"
    name: analytics
    project_id: 12
    engine: clickhouse
    version: "{{ clickhouse_version }}"
    plan: "{{ clickhouse_plan }}"
    allowed_cidrs: [203.0.113.0/24]

- name: Allow the office and the addresses of a Managed List
  cubepathinc.cloud.managed_database:
    api_token: "{{ cubepath_token }}"
    name: analytics
    allowed_cidrs: [203.0.113.0/24]
    allowed_cidr_lists: ["{{ office_list_uuid }}"]

- name: Scale it to 5 nodes
  cubepathinc.cloud.managed_database:
    api_token: "{{ cubepath_token }}"
    name: app-db
    replicas: 5

- name: Delete it
  cubepathinc.cloud.managed_database:
    api_token: "{{ cubepath_token }}"
    name: app-db
    protected: false
    state: absent
'''

RETURN = r'''
managed_database:
    description:
        - Managed database details (engine, version, status, endpoint, plan, location, backup policy...).
        - C(allowed_cidrs) are the networks typed on the database, C(allowed_cidr_lists) the UUIDs of its Managed Lists
          and C(allowed_cidrs_effective) the networks the firewall applies (null when open to any address).
    type: dict
    returned: when I(state=present)
'''

import traceback

from ansible.module_utils.basic import AnsibleModule, missing_required_lib
from ansible_collections.cubepathinc.cloud.plugins.module_utils.cubepath_api import CubePathAPI, cubepath_argument_spec
from ansible_collections.cubepathinc.cloud.plugins.module_utils.cubepath_common import exit_absent_unchanged, wait_for
from ansible_collections.cubepathinc.cloud.plugins.module_utils.cubepath_managed_database import find_instance, resolve_plan

# ipaddress is in the standard library from Python 3.3; on Python 2.7 it is the ipaddress package.
try:
    import ipaddress
    IPADDRESS_IMPORT_ERROR = None
except ImportError:
    ipaddress = None
    IPADDRESS_IMPORT_ERROR = traceback.format_exc()

# Statuses in which the database accepts day-2 operations.
OPERABLE = ('active', 'degraded')
# Statuses that settle by themselves; the module waits them out before acting.
TRANSIENT = ('provisioning', 'updating', 'scaling', 'backing_up', 'restoring')


def normalize_cidrs(module, values, allow_empty=False):
    """The networks as the API keeps them (a host is a /32, host bits are cleared), sorted."""
    if not values:
        if allow_empty:
            return []
        module.fail_json(msg='allowed_cidrs must not be empty: use open_to_any_address=true to open the database to any address')
    out = set()
    for value in values:
        try:
            out.add(str(ipaddress.ip_network(value.strip(), strict=False)))
        except ValueError:
            module.fail_json(msg='%s is not an IPv4 or IPv6 network' % value)
    return sorted(out)


def normalize_lists(module, values):
    """The list UUIDs, trimmed, without duplicates, sorted."""
    out = set()
    for value in values:
        value = value.strip()
        if not value:
            module.fail_json(msg='allowed_cidr_lists must not contain empty values')
        out.add(value)
    return sorted(out)


class Runner(object):
    def __init__(self, module, api):
        self.module = module
        self.api = api
        self.p = module.params
        self.timeout = module.params['wait_timeout']

    def fetch(self):
        md = find_instance(self.api, self.p['name'])
        if md is None:
            return None
        return self.api.get('/managed-databases/%s' % md['uuid'])

    def wait(self, done):
        return wait_for(self.module, self.fetch, done, self.timeout, interval=15)

    def settle(self, md):
        if md and md.get('status') in TRANSIENT:
            return self.wait(lambda m: m is None or m.get('status') not in TRANSIENT)
        return md

    def absent(self, md):
        module, p = self.module, self.p
        if md is None:
            exit_absent_unchanged(module, self.api, 'Managed database')
        if module.check_mode:
            module.exit_json(changed=True)
        if p['wait']:
            md = self.settle(self.fetch()) or md
        if p.get('protected') is False and md.get('protected'):
            self.api.post('/managed-databases/%s/protection' % md['uuid'], {'enabled': False})
        if md.get('status') != 'deleting':
            self.api.delete('/managed-databases/%s' % md['uuid'])
        if p['wait']:
            self.wait(lambda m: m is None)
        module.exit_json(changed=True)

    def create(self):
        module, p = self.module, self.p
        missing = [k for k in ('project_id', 'engine', 'version', 'plan') if p.get(k) is None]
        if missing:
            module.fail_json(msg='%s required to create the managed database' % ', '.join(missing))
        if module.check_mode:
            module.exit_json(changed=True)
        plan = resolve_plan(module, self.api, p['plan'], p['engine'], p.get('location'))
        data = {
            'project_id': p['project_id'],
            'name': p['name'],
            'engine': p['engine'],
            'version': p['version'],
            'plan_uuid': plan['uuid'],
        }
        if p.get('replicas') is not None:
            data['replicas'] = p['replicas']
        lists = normalize_lists(module, p['allowed_cidr_lists']) if p.get('allowed_cidr_lists') else []
        if p.get('allowed_cidrs') is not None:
            typed = normalize_cidrs(module, p['allowed_cidrs'], allow_empty=bool(lists))
            if typed:
                data['allowed_cidrs'] = typed
        if lists:
            data['allowed_cidr_lists'] = lists
        if p.get('topology'):
            data['topology'] = p['topology']
        backup = {}
        if p.get('backup_hour_utc') is not None:
            backup['hour_utc'] = p['backup_hour_utc']
        if p.get('backup_retention_days') is not None:
            backup['retention_days'] = p['backup_retention_days']
        if backup:
            data['backup'] = backup
        # The platform builds one database per organization at a time and answers 409 meanwhile;
        # with wait=true keep retrying until the other creation is done.
        self.api.post('/managed-databases/', data, busy_timeout=self.timeout if p['wait'] else 0)

    def update(self, current):
        """Label, backup policy and protection. Returns True when something changed."""
        module, p = self.module, self.p
        changed = False
        update = {}
        if p.get('label') is not None and p['label'] != current.get('label'):
            update['label'] = p['label']
        backup = {}
        if p.get('backup_hour_utc') is not None and p['backup_hour_utc'] != current.get('backup_hour_utc'):
            backup['hour_utc'] = p['backup_hour_utc']
        if p.get('backup_retention_days') is not None and p['backup_retention_days'] != current.get('backup_retention_days'):
            backup['retention_days'] = p['backup_retention_days']
        if backup:
            update['backup'] = backup
        current_typed = sorted(current.get('allowed_cidrs') or [])
        current_lists = sorted(current.get('allowed_cidr_lists') or [])
        wanted_lists = normalize_lists(module, p['allowed_cidr_lists']) if p.get('allowed_cidr_lists') is not None else None
        final_lists = current_lists if wanted_lists is None else wanted_lists
        wanted_typed = None
        if p.get('allowed_cidrs') is not None:
            wanted_typed = normalize_cidrs(module, p['allowed_cidrs'], allow_empty=bool(final_lists))
            if wanted_typed != current_typed:
                update['allowed_cidrs'] = wanted_typed
        if wanted_lists is not None:
            final_typed = current_typed if wanted_typed is None else wanted_typed
            if not wanted_lists and not final_typed:
                module.fail_json(msg='allowed_cidr_lists must not be empty when the database has no allowed_cidrs: '
                                     'use open_to_any_address=true to open the database to any address')
            if wanted_lists != current_lists:
                update['allowed_cidr_lists'] = wanted_lists or None
        if p.get('open_to_any_address') and (current_typed or current_lists):
            update['allowed_cidrs'] = None
            if current_lists:
                update['allowed_cidr_lists'] = None
        if update:
            if module.check_mode:
                module.exit_json(changed=True, managed_database=current)
            self.api.patch('/managed-databases/%s' % current['uuid'], update)
            changed = True
        if p.get('protected') is not None and p['protected'] != bool(current.get('protected')):
            if module.check_mode:
                module.exit_json(changed=True, managed_database=current)
            self.api.post('/managed-databases/%s/protection' % current['uuid'], {'enabled': p['protected']})
            changed = True
        return changed

    def scale(self, current):
        """The API takes exactly one of plan or replicas per request, so they go one after the other."""
        module, p = self.module, self.p
        scales = []
        if p.get('plan'):
            plan = resolve_plan(module, self.api, p['plan'], current.get('engine'), p.get('location'))
            if plan['uuid'] != (current.get('plan') or {}).get('uuid'):
                scales.append({'plan_uuid': plan['uuid']})
        if p.get('replicas') is not None and p['replicas'] != current.get('replicas'):
            scales.append({'replicas': p['replicas']})
            if p['replicas'] < (current.get('replicas') or 0) and p.get('confirm_data_redundancy_loss'):
                scales[-1]['confirm_data_redundancy_loss'] = True
        for i, scale in enumerate(scales):
            if module.check_mode:
                module.exit_json(changed=True, managed_database=current)
            if current.get('status') not in OPERABLE:
                module.fail_json(msg='The managed database must be active to scale it (status: %s)' % current.get('status'),
                                 managed_database=current)
            self.api.post('/managed-databases/%s/scale' % current['uuid'], scale)
            if p['wait'] or i < len(scales) - 1:
                current = self.wait(lambda m: m is not None and m.get('status') in OPERABLE + ('error',))
        return bool(scales)


def main():
    argument_spec = cubepath_argument_spec()
    argument_spec.update(
        state=dict(type='str', default='present', choices=['present', 'absent']),
        name=dict(type='str', required=True),
        project_id=dict(type='int'),
        engine=dict(type='str', choices=['mysql', 'postgresql', 'valkey', 'clickhouse', 'kafka']),
        version=dict(type='str'),
        plan=dict(type='str'),
        location=dict(type='str'),
        replicas=dict(type='int'),
        topology=dict(type='str'),
        label=dict(type='str'),
        backup_hour_utc=dict(type='int'),
        backup_retention_days=dict(type='int'),
        allowed_cidrs=dict(type='list', elements='str'),
        allowed_cidr_lists=dict(type='list', elements='str'),
        open_to_any_address=dict(type='bool'),
        confirm_data_redundancy_loss=dict(type='bool', default=False),
        protected=dict(type='bool'),
        wait=dict(type='bool', default=True),
        wait_timeout=dict(type='int', default=3600),
    )
    module = AnsibleModule(
        argument_spec=argument_spec,
        mutually_exclusive=[('allowed_cidrs', 'open_to_any_address'), ('allowed_cidr_lists', 'open_to_any_address')],
        supports_check_mode=True,
    )
    if IPADDRESS_IMPORT_ERROR:
        module.fail_json(msg=missing_required_lib('ipaddress'), exception=IPADDRESS_IMPORT_ERROR)
    runner = Runner(module, CubePathAPI(module))

    md = find_instance(runner.api, module.params['name'])
    if module.params['state'] == 'absent':
        runner.absent(md)

    changed = False
    if md is None:
        runner.create()
        changed = True

    current = runner.fetch()
    if module.params['wait']:
        current = runner.settle(current)
        if current and current.get('status') == 'error':
            module.fail_json(msg='The managed database ended in error', managed_database=current)

    changed = runner.update(current) or changed
    changed = runner.scale(current) or changed
    module.exit_json(changed=changed, managed_database=runner.fetch())


if __name__ == '__main__':
    main()
