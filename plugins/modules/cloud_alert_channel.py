#!/usr/bin/python
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)
from __future__ import absolute_import, division, print_function
__metaclass__ = type

DOCUMENTATION = r'''
module: cloud_alert_channel
short_description: Manage Cloud Alerts notification channels on CubePath Cloud
description:
    - Create, update or delete the channels that Cloud Alerts notify (email, Slack, Discord, Microsoft Teams,
      Telegram, a signed webhook, or an on-call service such as PagerDuty, Squadcast or Better Stack)
      (see M(cubepathinc.cloud.cloud_alert)).
    - The module finds an existing channel by I(name). The type of a channel cannot be changed.
    - Each type takes its own options, and the module fails when one does not belong to the type of the channel.
      C(email) takes none; C(slack), C(discord), C(squadcast), C(betterstack), C(signed_webhook) and C(teams) need
      I(webhook_url); C(pagerduty) needs I(routing_key); C(telegram) needs I(bot_token) and I(chat_id).
    - The API only shows the end of a secret (a URL as C(scheme://host/***abcd), any other secret as C(****abcd)),
      so a new secret that has the same host and ending, or the same last 4 characters, is not detected as a change.
    - A channel that an alert still uses cannot be deleted. A channel of an on-call service or a signed webhook
      with an open incident cannot be deleted or disabled either.
version_added: "1.5.0"
author: CubePath (@cubepath)
extends_documentation_fragment:
    - cubepathinc.cloud.cubepath
options:
    state:
        description: Desired state of the channel.
        type: str
        default: present
        choices: [present, absent]
    name:
        description: Name of the channel (1 to 64 characters), unique in the organization.
        type: str
        required: true
    type:
        description:
            - Channel type. Required to create the channel.
            - C(email) notifies the organization's alert recipients and takes no other option.
            - C(teams), C(telegram), C(pagerduty), C(squadcast), C(betterstack) and C(signed_webhook) were added in 2.5.0.
        type: str
        choices: [slack, discord, email, teams, telegram, pagerduty, squadcast, betterstack, signed_webhook]
    webhook_url:
        description:
            - Incoming webhook URL (https) of a C(slack), C(discord), C(teams), C(squadcast), C(betterstack) or
              C(signed_webhook) channel.
        type: str
    routing_key:
        description: PagerDuty Events API v2 integration (routing) key of a C(pagerduty) channel, 32 letters and numbers.
        type: str
        version_added: "2.5.0"
    bot_token:
        description: Telegram bot token of a C(telegram) channel (C(123456:ABC...)).
        type: str
        version_added: "2.5.0"
    auth_token:
        description: Optional token that a C(signed_webhook) channel sends as a Bearer Authorization header. An empty text removes it.
        type: str
        version_added: "2.5.0"
    chat_id:
        description: Telegram chat of a C(telegram) channel, a number (C(-1001234567890)) or C(@channelname).
        type: str
        version_added: "2.5.0"
    region:
        description: PagerDuty service region of a C(pagerduty) channel. The API uses C(us) when it is left out.
        type: str
        choices: [us, eu]
        version_added: "2.5.0"
    severity:
        description:
            - Severity that a C(pagerduty), C(squadcast), C(betterstack) or C(signed_webhook) channel sends.
            - The API uses C(auto), the severity of the alert, when it is left out.
        type: str
        choices: [auto, critical, error, warning, info]
        version_added: "2.5.0"
    lang:
        description: Language of the messages of a channel that is not C(email), C(slack) or C(discord).
        type: str
        choices: [en, es]
        version_added: "2.5.0"
    enabled:
        description: Whether the channel sends notifications.
        type: bool
'''

EXAMPLES = r'''
- name: Slack channel for alerts
  cubepathinc.cloud.cloud_alert_channel:
    api_token: "{{ cubepath_token }}"
    name: ops-slack
    type: slack
    webhook_url: "{{ slack_webhook_url }}"

- name: PagerDuty channel in the EU region
  cubepathinc.cloud.cloud_alert_channel:
    api_token: "{{ cubepath_token }}"
    name: oncall-pagerduty
    type: pagerduty
    routing_key: "{{ pagerduty_routing_key }}"
    region: eu
    severity: critical

- name: Signed webhook, keeping the signing secret the API creates
  cubepathinc.cloud.cloud_alert_channel:
    api_token: "{{ cubepath_token }}"
    name: incident-tool
    type: signed_webhook
    webhook_url: https://alerts.example.com/cubepath
    auth_token: "{{ webhook_bearer_token }}"
  register: hook
  no_log: true

- name: Telegram channel
  cubepathinc.cloud.cloud_alert_channel:
    api_token: "{{ cubepath_token }}"
    name: ops-telegram
    type: telegram
    bot_token: "{{ telegram_bot_token }}"
    chat_id: "-1001234567890"
'''

RETURN = r'''
channel:
    description: Channel details (C(id), C(name), C(type), C(config), C(enabled)). Secrets of C(config) are masked.
    type: dict
    returned: when I(state=present)
signing_secret:
    description:
        - Signing secret (C(whsec_...)) of a new C(signed_webhook) channel, used to verify the signature of each delivery.
        - The API shows it once, when it creates the channel. Use C(no_log) on the task that registers it.
    type: str
    returned: when a C(signed_webhook) channel is created
    version_added: "2.5.0"
'''

from ansible.module_utils.basic import AnsibleModule
from ansible.module_utils.six.moves.urllib.parse import urlsplit
from ansible_collections.cubepathinc.cloud.plugins.module_utils.cubepath_api import CubePathAPI, cubepath_argument_spec
from ansible_collections.cubepathinc.cloud.plugins.module_utils.cubepath_alerts import CHANNELS, find_channel


SECRET_OPTIONS = ('webhook_url', 'routing_key', 'bot_token', 'auth_token')
PUBLIC_OPTIONS = ('chat_id', 'region', 'severity', 'lang')
OPTIONS = SECRET_OPTIONS + PUBLIC_OPTIONS
# What the API stores when a public option is left out: reading it back is not a difference.
API_DEFAULTS = {'region': 'us', 'severity': 'auto'}

# Which options each type takes: (required, optional). The API validates the values.
TYPES = {
    'email': ((), ()),
    'slack': (('webhook_url',), ()),
    'discord': (('webhook_url',), ()),
    'pagerduty': (('routing_key',), ('region', 'severity', 'lang')),
    'squadcast': (('webhook_url',), ('severity', 'lang')),
    'betterstack': (('webhook_url',), ('severity', 'lang')),
    'signed_webhook': (('webhook_url',), ('auth_token', 'severity', 'lang')),
    'teams': (('webhook_url',), ('lang',)),
    'telegram': (('bot_token', 'chat_id'), ('lang',)),
}


def masked(url, name='webhook_url'):
    """The form the API shows a secret in.

    A webhook URL keeps scheme and host and its last 4 characters (scheme://host/***last4); any other
    secret is **** and its last 4 characters from 16 characters up, and ******** below.
    """
    if name == 'webhook_url':
        parts = urlsplit(url)
        return '%s://%s/***%s' % (parts.scheme, parts.netloc, url[-4:] if len(url) > 4 else '')
    if len(url) >= 16:
        return '****%s' % url[-4:]
    return '********'


def given(params):
    """The channel options the task sets, as text."""
    return dict((k, params[k]) for k in OPTIONS if params.get(k) is not None)


def check_options(module, channel_type, values):
    required, optional = TYPES[channel_type]
    for key in values:
        if key not in required and key not in optional:
            module.fail_json(msg='%s is not an option of a %s channel' % (key, channel_type))
    return required


def changed_options(channel_type, values, shown):
    """The options whose value differs from what the API shows (secrets compared by their masked form).

    An empty text removes an optional option; for a required one it is ignored, as it always was.
    """
    required = TYPES.get(channel_type, ((), ()))[0]
    changes = {}
    for key, value in values.items():
        current = shown.get(key)
        if value == '':
            if current and key not in required:
                changes[key] = ''
        elif key in SECRET_OPTIONS:
            if current is None or masked(value, key) != current:
                changes[key] = value
        elif current != value and not (current is None and API_DEFAULTS.get(key) == value):
            changes[key] = value
    return changes


def main():
    argument_spec = cubepath_argument_spec()
    argument_spec.update(
        state=dict(type='str', default='present', choices=['present', 'absent']),
        name=dict(type='str', required=True),
        type=dict(type='str', choices=sorted(TYPES)),
        webhook_url=dict(type='str', no_log=True),
        routing_key=dict(type='str', no_log=True),
        bot_token=dict(type='str', no_log=True),
        auth_token=dict(type='str', no_log=True),
        chat_id=dict(type='str'),
        region=dict(type='str', choices=['us', 'eu']),
        severity=dict(type='str', choices=['auto', 'critical', 'error', 'warning', 'info']),
        lang=dict(type='str', choices=['en', 'es']),
        enabled=dict(type='bool'),
    )
    module = AnsibleModule(argument_spec=argument_spec, supports_check_mode=True)

    api = CubePathAPI(module)
    p = module.params
    existing = find_channel(api, p['name'])

    if p['state'] == 'absent':
        if existing is None:
            module.exit_json(changed=False)
        if module.check_mode:
            module.exit_json(changed=True)
        api.delete('%s%s' % (CHANNELS, existing['id']))
        module.exit_json(changed=True)

    values = given(p)
    if (p.get('type') or (existing or {}).get('type')) == 'email':
        values.pop('webhook_url', None)  # an email channel has always ignored it

    if existing is None:
        if not p.get('type'):
            module.fail_json(msg='type is required to create a channel')
        required = check_options(module, p['type'], values)
        for key in required:
            if not values.get(key):
                module.fail_json(msg='%s is required for a %s channel' % (key, p['type']))
        if module.check_mode:
            module.exit_json(changed=True)
        data = {'name': p['name'], 'type': p['type'], 'config': dict((k, v) for k, v in values.items() if v != '')}
        if p.get('enabled') is not None:
            data['enabled'] = p['enabled']
        created = api.post(CHANNELS, data)
        result = {}
        if isinstance(created, dict) and created.get('signing_secret'):
            result['signing_secret'] = created['signing_secret']
        module.exit_json(changed=True, channel=find_channel(api, p['name']), **result)

    if p.get('type') and p['type'] != existing.get('type'):
        module.fail_json(msg='The type of channel %s is %s and cannot be changed' % (p['name'], existing.get('type')))
    channel_type = existing.get('type')
    if channel_type in TYPES:
        check_options(module, channel_type, values)
    update = {}
    if p.get('enabled') is not None and p['enabled'] != existing.get('enabled'):
        update['enabled'] = p['enabled']
    config = changed_options(channel_type, values, existing.get('config') or {})
    if config:
        update['config'] = config
    if not update:
        module.exit_json(changed=False, channel=existing)
    if module.check_mode:
        module.exit_json(changed=True, channel=existing)
    api.put('%s%s' % (CHANNELS, existing['id']), update)
    module.exit_json(changed=True, channel=find_channel(api, p['name']))


if __name__ == '__main__':
    main()
