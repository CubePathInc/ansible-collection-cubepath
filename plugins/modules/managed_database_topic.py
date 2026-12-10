#!/usr/bin/python
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)
from __future__ import absolute_import, division, print_function
__metaclass__ = type

DOCUMENTATION = r'''
module: managed_database_topic
short_description: Manage topics of a CubePath Apache Kafka managed database
description:
    - Create, change or delete a topic of an Apache Kafka managed database.
    - The module finds an existing topic by I(name). Topics created with your own Kafka client are listed too
      and can be changed or deleted here.
    - The replication factor is the number of servers of the database and cannot be set.
    - Creation, changes and deletion are asynchronous. By default the module waits until the topic is C(active),
      or gone when I(state=absent).
version_added: "2.1.0"
author: CubePath (@cubepath)
extends_documentation_fragment:
    - cubepathinc.cloud.cubepath
options:
    state:
        description: Desired state of the topic.
        type: str
        default: present
        choices: [present, absent]
    managed_database:
        description: Name or UUID of the managed database.
        type: str
        required: true
    name:
        description:
            - Topic name, 1 to 249 letters, digits, C(.), C(_) or C(-). It cannot start with C(__) and cannot
              differ from another topic only by C(.) against C(_).
        type: str
        required: true
    partitions:
        description:
            - Number of partitions, from 1 to the cap of the plan. Required to create the topic.
            - Partitions can only grow; a lower value than the topic has fails.
        type: int
    retention_ms:
        description: How long a message is kept, from 3600000 (1 hour) to 31536000000 (365 days). Not changed when omitted.
        type: int
    retention_bytes:
        description:
            - Bytes kept per partition and per replica, at least 1048576. Not changed when omitted.
        type: int
    cleanup_policy:
        description: Cleanup policy. C(delete) when the topic is created and the option is omitted.
        type: str
        choices: [delete, compact, 'compact,delete']
    max_message_bytes:
        description: Largest message accepted, from 1024 to 16777216. Not changed when omitted.
        type: int
    wait:
        description: Wait until the topic is C(active), or deleted when I(state=absent).
        type: bool
        default: true
    wait_timeout:
        description: Seconds to wait when I(wait=true).
        type: int
        default: 600
'''

EXAMPLES = r'''
- name: Create a topic that keeps messages for 7 days
  cubepathinc.cloud.managed_database_topic:
    api_token: "{{ cubepath_token }}"
    managed_database: events
    name: orders
    partitions: 6
    retention_ms: 604800000

- name: Add partitions
  cubepathinc.cloud.managed_database_topic:
    api_token: "{{ cubepath_token }}"
    managed_database: events
    name: orders
    partitions: 12

- name: Delete it with all its messages
  cubepathinc.cloud.managed_database_topic:
    api_token: "{{ cubepath_token }}"
    managed_database: events
    name: orders
    state: absent
'''

RETURN = r'''
topic:
    description:
        - Topic details, C(uuid), C(name), C(partitions), C(replication_factor), C(retention_ms), C(retention_bytes),
          C(cleanup_policy), C(max_message_bytes), C(source) and C(status).
    type: dict
    returned: when I(state=present)
'''

from ansible.module_utils.basic import AnsibleModule
from ansible_collections.cubepathinc.cloud.plugins.module_utils.cubepath_api import CubePathAPI, cubepath_argument_spec
from ansible_collections.cubepathinc.cloud.plugins.module_utils.cubepath_common import as_list, wait_for
from ansible_collections.cubepathinc.cloud.plugins.module_utils.cubepath_managed_database import require_instance

SETTINGS = ('retention_ms', 'retention_bytes', 'cleanup_policy', 'max_message_bytes')


def main():
    argument_spec = cubepath_argument_spec()
    argument_spec.update(
        state=dict(type='str', default='present', choices=['present', 'absent']),
        managed_database=dict(type='str', required=True),
        name=dict(type='str', required=True),
        partitions=dict(type='int'),
        retention_ms=dict(type='int'),
        retention_bytes=dict(type='int'),
        cleanup_policy=dict(type='str', choices=['delete', 'compact', 'compact,delete']),
        max_message_bytes=dict(type='int'),
        wait=dict(type='bool', default=True),
        wait_timeout=dict(type='int', default=600),
    )
    module = AnsibleModule(argument_spec=argument_spec, supports_check_mode=True)

    api = CubePathAPI(module)
    p = module.params
    name = p['name']
    timeout = p['wait_timeout']
    md = require_instance(module, api, p['managed_database'])
    base = '/managed-databases/%s/topics' % md['uuid']

    def fetch():
        return next((t for t in as_list(api.get(base)) if t.get('name') == name), None)

    def settled(topic):
        return topic is not None and topic.get('status') not in ('pending', 'deleting')

    existing = fetch()

    if p['state'] == 'absent':
        if existing is None:
            module.exit_json(changed=False)
        if module.check_mode:
            module.exit_json(changed=True)
        if existing.get('status') != 'deleting':
            api.delete('%s/%s' % (base, existing['uuid']))
        if p['wait']:
            wait_for(module, fetch, lambda t: t is None, timeout)
        module.exit_json(changed=True)

    changed = False
    if existing is None:
        if p.get('partitions') is None:
            module.fail_json(msg='partitions is required to create the topic')
        if module.check_mode:
            module.exit_json(changed=True)
        data = {'name': name, 'partitions': p['partitions']}
        for key in SETTINGS:
            if p.get(key) is not None:
                data[key] = p[key]
        api.post(base, data)
        changed = True
        existing = fetch()
    elif p['wait'] and existing.get('status') == 'pending':
        existing = wait_for(module, fetch, settled, timeout)

    if existing is not None and not changed:
        if existing.get('status') != 'active':
            module.fail_json(msg='The topic must be active to change it (status: %s)' % existing.get('status'), topic=existing)
        update = {}
        if p.get('partitions') is not None and p['partitions'] != existing.get('partitions'):
            if p['partitions'] < existing.get('partitions', 0):
                module.fail_json(msg='Partitions can only grow: the topic has %s' % existing.get('partitions'), topic=existing)
            update['partitions'] = p['partitions']
        for key in SETTINGS:
            if p.get(key) is not None and p[key] != existing.get(key):
                update[key] = p[key]
        if update:
            if module.check_mode:
                module.exit_json(changed=True, topic=existing)
            api.patch('%s/%s' % (base, existing['uuid']), update)
            changed = True
            existing = fetch()

    if p['wait'] and existing is not None and existing.get('status') == 'pending':
        existing = wait_for(module, fetch, settled, timeout)
    module.exit_json(changed=changed, topic=existing)


if __name__ == '__main__':
    main()
