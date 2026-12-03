#!/usr/bin/python
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)
from __future__ import absolute_import, division, print_function
__metaclass__ = type

DOCUMENTATION = r'''
module: cdn_waf_rule
short_description: Manage CDN WAF rules on CubePath Cloud
description:
    - Create, update, or delete CDN WAF rules on CubePath Cloud.
version_added: "1.1.0"
author: CubePath (@cubepath)
extends_documentation_fragment:
    - cubepathinc.cloud.cubepath
options:
    state:
        description: Desired state.
        type: str
        default: present
        choices: [present, absent]
    zone_uuid:
        description: CDN zone UUID.
        type: str
        required: true
    name:
        description: WAF rule name. Required when I(state=present).
        type: str
    rule_type:
        description: WAF rule type. Required when I(state=present).
        type: str
        choices: [rate_limit, ip_block, geo_block, custom, firewall_ip, firewall_country, firewall_asn, firewall_ua, js_challenge, bypass, block]
    action:
        description:
            - Action when triggered.
            - For the firewall rule types (C(firewall_ip), C(firewall_country), C(firewall_asn), C(firewall_ua)) it
              is written to C(action_config.action) unless I(action_config) already sets it, and only C(block),
              C(challenge) and C(allow) are valid. C(allow) lets the matching visitors through the rules that follow
              and is not valid for C(firewall_ua) nor with Token Auth. C(challenge) and C(allow) are refused (422)
              until the platform enables them.
            - C(log) is only for the other rule types.
        type: str
        choices: [block, challenge, allow, log]
        default: block
    priority:
        description: Priority (1-10000).
        type: int
        default: 100
    config:
        description: Rule configuration (dict).
        type: dict
    action_config:
        description:
            - Action configuration (dict) sent as C(action_config), for example C({block_ips: [203.0.113.7]}) for
              C(firewall_ip) or C({skip: [bot_protection, reputation]}) for C(bypass).
            - A rate limit takes C(requests), C(period), C(by) (ip, ip_path, net, asn, country, ja4, header, cookie,
              query), C(by_name), C(count_status), C(action) (block, challenge) and C(mitigation_timeout).
            - I(match_conditions) accept C(ja4), a list of JA4 TLS fingerprints.
        type: dict
        version_added: "2.1.0"
    match_conditions:
        description: Match conditions (dict).
        type: dict
    enabled:
        description: Enable or disable.
        type: bool
        default: true
    rule_uuid:
        description: WAF rule UUID for updates or deletion.
        type: str
'''

EXAMPLES = r'''
- name: Create rate limit WAF rule
  cubepathinc.cloud.cdn_waf_rule:
    api_token: "{{ cubepath_token }}"
    zone_uuid: "abc-123"
    name: api-rate-limit
    rule_type: rate_limit
    action: block
    config:
      requests_per_second: 100
      burst: 200
    state: present

- name: Send visitors of a hosting network to the JavaScript challenge
  cubepathinc.cloud.cdn_waf_rule:
    api_token: "{{ cubepath_token }}"
    zone_uuid: "abc-123"
    name: challenge-hosting
    rule_type: firewall_asn
    action: challenge
    action_config:
      block_asns: [14061]
    state: present

- name: Let API clients through the bot protection and the security level
  cubepathinc.cloud.cdn_waf_rule:
    api_token: "{{ cubepath_token }}"
    zone_uuid: "abc-123"
    name: api-clients
    rule_type: bypass
    action_config:
      skip: [bot_protection, reputation]
    match_conditions:
      user_agent: "my-api-client/*"
    state: present

- name: Delete WAF rule
  cubepathinc.cloud.cdn_waf_rule:
    api_token: "{{ cubepath_token }}"
    zone_uuid: "abc-123"
    rule_uuid: "def-456"
    state: absent
'''

RETURN = r'''
waf_rule:
    description: WAF rule details.
    type: dict
    returned: on success
'''

from ansible.module_utils.basic import AnsibleModule
from ansible_collections.cubepathinc.cloud.plugins.module_utils.cubepath_api import CubePathAPI, cubepath_argument_spec


FIREWALL_RULE_TYPES = ('firewall_ip', 'firewall_country', 'firewall_asn', 'firewall_ua')


def firewall_action_config(module, rule_type):
    """action_config of a firewall rule with the module action written in it (action_config wins)."""
    action = module.params['action']
    if action == 'log':
        module.fail_json(msg='action log is not valid for %s, use block, challenge or allow' % rule_type)
    if action == 'allow' and rule_type == 'firewall_ua':
        module.fail_json(msg='action allow is not valid for firewall_ua, use block or challenge')
    config = dict(module.params.get('action_config') or {})
    config.setdefault('action', action)
    return config


def main():
    argument_spec = cubepath_argument_spec()
    argument_spec.update(
        state=dict(type='str', default='present', choices=['present', 'absent']),
        zone_uuid=dict(type='str', required=True),
        name=dict(type='str'),
        rule_type=dict(type='str', choices=['rate_limit', 'ip_block', 'geo_block', 'custom', 'firewall_ip', 'firewall_country',
                                            'firewall_asn', 'firewall_ua', 'js_challenge', 'bypass', 'block']),
        action=dict(type='str', default='block', choices=['block', 'challenge', 'allow', 'log']),
        priority=dict(type='int', default=100),
        config=dict(type='dict'),
        action_config=dict(type='dict'),
        match_conditions=dict(type='dict'),
        enabled=dict(type='bool', default=True),
        rule_uuid=dict(type='str'),
    )

    module = AnsibleModule(
        argument_spec=argument_spec,
        required_if=[
            ('state', 'present', ['name', 'rule_type']),
            ('state', 'absent', ['rule_uuid']),
        ],
        supports_check_mode=True,
    )

    api = CubePathAPI(module)
    state = module.params['state']
    zone_uuid = module.params['zone_uuid']
    rule_uuid = module.params.get('rule_uuid')

    if state == 'present':
        if rule_uuid:
            data = {}
            rule_type = module.params.get('rule_type')
            for field in ('name', 'action', 'priority', 'config', 'action_config', 'match_conditions', 'enabled'):
                if module.params.get(field) is not None:
                    data[field] = module.params[field]
            if rule_type in FIREWALL_RULE_TYPES:
                data.pop('action', None)
                data['action_config'] = firewall_action_config(module, rule_type)
            if module.check_mode:
                module.exit_json(changed=True)
            result = api.patch('/cdn/zones/%s/waf-rules/%s' % (zone_uuid, rule_uuid), data)
            module.exit_json(changed=True, waf_rule=result)

        if module.check_mode:
            module.exit_json(changed=True)

        data = {
            'name': module.params['name'],
            'rule_type': module.params['rule_type'],
            'priority': module.params['priority'],
            'enabled': module.params['enabled'],
        }
        if module.params['rule_type'] in FIREWALL_RULE_TYPES:
            data['action_config'] = firewall_action_config(module, module.params['rule_type'])
        else:
            data['action'] = module.params['action']
            if module.params.get('action_config'):
                data['action_config'] = module.params['action_config']
        if module.params.get('config'):
            data['config'] = module.params['config']
        if module.params.get('match_conditions'):
            data['match_conditions'] = module.params['match_conditions']

        result = api.post('/cdn/zones/%s/waf-rules' % zone_uuid, data)
        module.exit_json(changed=True, waf_rule=result)

    elif state == 'absent':
        if module.check_mode:
            module.exit_json(changed=True)
        api.delete('/cdn/zones/%s/waf-rules/%s' % (zone_uuid, rule_uuid))
        module.exit_json(changed=True)


if __name__ == '__main__':
    main()
