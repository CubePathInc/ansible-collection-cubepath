#!/usr/bin/python
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)
from __future__ import absolute_import, division, print_function
__metaclass__ = type

DOCUMENTATION = r'''
module: managed_database_acl
short_description: Manage access rules (ACL) of a CubePath Apache Kafka managed database
description:
    - Create or delete an access rule that gives a user of an Apache Kafka managed database access to topics.
    - A user has access to nothing until it has a rule, and a user can have up to 100 rules.
    - A rule is identified by I(user), I(role), I(topic_pattern_type) and I(topic_pattern). A rule cannot be changed,
      delete it and create it again.
    - Creation and deletion are asynchronous. By default the module waits until the rule is C(active),
      or gone when I(state=absent).
version_added: "2.1.0"
author: CubePath (@cubepath)
extends_documentation_fragment:
    - cubepathinc.cloud.cubepath
options:
    state:
        description: Desired state of the rule.
        type: str
        default: present
        choices: [present, absent]
    managed_database:
        description: Name or UUID of the managed database.
        type: str
        required: true
    user:
        description: User name or UUID of an active user of the managed database.
        type: str
        required: true
    role:
        description:
            - C(producer) writes, C(consumer) reads and uses its groups, C(producer_consumer) does both and
              C(admin) also reads the configuration of the topics it matches and deletes their consumer groups.
            - No role creates, changes or deletes topics through the rule, the M(cubepathinc.cloud.managed_database_topic)
              module does. With I(topic_pattern_type=prefixed) every role but C(consumer) can also create topics under the
              prefix with its own Kafka client.
        type: str
        required: true
        choices: [producer, consumer, producer_consumer, admin]
    topic_pattern_type:
        description: C(literal) names one topic, C(prefixed) every topic that starts with I(topic_pattern).
        type: str
        default: literal
        choices: [literal, prefixed]
    topic_pattern:
        description:
            - The topic name or its start, 1 to 249 letters, digits, C(.), C(_) or C(-). It cannot start with C(__).
            - A single C(*) with I(topic_pattern_type=literal) means every topic.
        type: str
        required: true
    group_pattern_type:
        description:
            - Consumer groups of the rule. Set it together with I(group_pattern).
            - When both are omitted the groups follow the topics. Not allowed for C(producer).
        type: str
        choices: [literal, prefixed]
    group_pattern:
        description: Consumer group name or its start. Set it together with I(group_pattern_type).
        type: str
    wait:
        description: Wait until the rule is C(active), or deleted when I(state=absent).
        type: bool
        default: true
    wait_timeout:
        description: Seconds to wait when I(wait=true).
        type: int
        default: 600
'''

EXAMPLES = r'''
- name: Let a service write to every topic that starts with orders
  cubepathinc.cloud.managed_database_acl:
    api_token: "{{ cubepath_token }}"
    managed_database: events
    user: orders_writer
    role: producer
    topic_pattern_type: prefixed
    topic_pattern: orders

- name: Let another read one topic with its own consumer groups
  cubepathinc.cloud.managed_database_acl:
    api_token: "{{ cubepath_token }}"
    managed_database: events
    user: billing
    role: consumer
    topic_pattern: orders
    group_pattern_type: prefixed
    group_pattern: billing-

- name: Remove a rule
  cubepathinc.cloud.managed_database_acl:
    api_token: "{{ cubepath_token }}"
    managed_database: events
    user: billing
    role: consumer
    topic_pattern: orders
    state: absent
'''

RETURN = r'''
acl:
    description: Rule details (C(uuid), C(user_uuid), C(role), C(topic_pattern_type), C(topic_pattern), C(group_pattern_type), C(group_pattern), C(status)).
    type: dict
    returned: when I(state=present)
'''

from ansible.module_utils.basic import AnsibleModule
from ansible_collections.cubepathinc.cloud.plugins.module_utils.cubepath_api import CubePathAPI, cubepath_argument_spec
from ansible_collections.cubepathinc.cloud.plugins.module_utils.cubepath_common import as_list, wait_for
from ansible_collections.cubepathinc.cloud.plugins.module_utils.cubepath_managed_database import find_user, require_instance


def effective_group(rule_type, rule_pattern, group_type, group_pattern):
    """The groups of a rule: null on both means the same type and pattern as the topics."""
    if group_type is None and group_pattern is None:
        return rule_type, rule_pattern
    return group_type, group_pattern


def main():
    argument_spec = cubepath_argument_spec()
    argument_spec.update(
        state=dict(type='str', default='present', choices=['present', 'absent']),
        managed_database=dict(type='str', required=True),
        user=dict(type='str', required=True),
        role=dict(type='str', required=True, choices=['producer', 'consumer', 'producer_consumer', 'admin']),
        topic_pattern_type=dict(type='str', default='literal', choices=['literal', 'prefixed']),
        topic_pattern=dict(type='str', required=True),
        group_pattern_type=dict(type='str', choices=['literal', 'prefixed']),
        group_pattern=dict(type='str'),
        wait=dict(type='bool', default=True),
        wait_timeout=dict(type='int', default=600),
    )
    module = AnsibleModule(
        argument_spec=argument_spec,
        required_together=[('group_pattern_type', 'group_pattern')],
        supports_check_mode=True,
    )

    api = CubePathAPI(module)
    p = module.params
    timeout = p['wait_timeout']
    md = require_instance(module, api, p['managed_database'])
    base = '/managed-databases/%s/acls' % md['uuid']
    user = find_user(module, api, md['uuid'], p['user'])

    def matches(rule):
        return (rule.get('user_uuid'), rule.get('role'), rule.get('topic_pattern_type'), rule.get('topic_pattern')) == (
            user['uuid'], p['role'], p['topic_pattern_type'], p['topic_pattern'])

    def fetch():
        return next((r for r in as_list(api.get(base, params={'user_uuid': user['uuid']})) if matches(r)), None)

    existing = fetch()

    if p['state'] == 'absent':
        if existing is None:
            module.exit_json(changed=False)
        if module.check_mode:
            module.exit_json(changed=True)
        if existing.get('status') != 'deleting':
            api.delete('%s/%s' % (base, existing['uuid']))
        if p['wait']:
            wait_for(module, fetch, lambda r: r is None, timeout)
        module.exit_json(changed=True)

    changed = False
    if existing is None:
        if user.get('status') != 'active':
            if module.check_mode:
                module.exit_json(changed=True)
            module.fail_json(msg='The user must be active to give it a rule (status: %s)' % user.get('status'))
        if module.check_mode:
            module.exit_json(changed=True)
        data = {
            'user_uuid': user['uuid'],
            'role': p['role'],
            'topic_pattern_type': p['topic_pattern_type'],
            'topic_pattern': p['topic_pattern'],
        }
        if p.get('group_pattern_type'):
            data['group_pattern_type'] = p['group_pattern_type']
            data['group_pattern'] = p['group_pattern']
        api.post(base, data)
        changed = True
        existing = fetch()
    elif p.get('group_pattern_type') and (p['group_pattern_type'], p['group_pattern']) != effective_group(
            existing['topic_pattern_type'], existing['topic_pattern'],
            existing.get('group_pattern_type'), existing.get('group_pattern')):
        module.fail_json(msg='The rule exists with other consumer groups and a rule cannot be changed: delete it and create it again',
                         acl=existing)

    if p['wait'] and existing is not None and existing.get('status') == 'pending':
        existing = wait_for(module, fetch, lambda r: r is not None and r.get('status') != 'pending', timeout)
    module.exit_json(changed=changed, acl=existing)


if __name__ == '__main__':
    main()
