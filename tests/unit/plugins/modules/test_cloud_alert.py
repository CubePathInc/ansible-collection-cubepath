# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)
from __future__ import absolute_import, division, print_function
__metaclass__ = type

from ansible_collections.cubepathinc.cloud.plugins.modules import cloud_alert, cloud_alert_channel

CHANNELS = [{'id': 'c-1', 'name': 'ops-slack', 'type': 'slack', 'enabled': True,
             'config': {'webhook_url': 'https://hooks.slack.com/***AbCd'}}]


def test_create_alert_with_channel_names(run):
    status, result, api = run(cloud_alert, {
        'name': 'cpu', 'project_id': 882, 'target_type': 'vps', 'target_id': '42', 'metric': 'cpu',
        'operator': 'gt', 'threshold': 90, 'channels': ['ops-slack'],
    }, {
        ('GET', '/triggers/'): [],
        ('GET', '/triggers/notificators/'): CHANNELS,
        ('POST', '/triggers/'): {'id': 't-1'},
    })
    assert status == 'exit' and result['changed']
    assert api.writes() == [('POST', '/triggers/', {
        'project_id': 882, 'name': 'cpu', 'target_type': 'vps', 'target_id': '42', 'metric_type': 'cpu',
        'operator': 'gt', 'threshold': 90.0,
        'actions': [{'action_type': 'notify', 'notificator_id': 'c-1', 'order': 0, 'enabled': True}],
    }, None)]


def test_create_organization_budget_alert(run):
    status, result, api = run(cloud_alert, {
        'name': 'budget', 'project_id': 882, 'target_type': 'organization', 'target_id': '7',
        'metric': 'storage_cost_month', 'operator': 'gte', 'threshold': 50, 'channels': ['ops-slack'],
    }, {
        ('GET', '/triggers/'): [],
        ('GET', '/triggers/notificators/'): CHANNELS,
        ('POST', '/triggers/'): {'id': 't-2', 'target_name': None},
    })
    assert status == 'exit' and result['changed']
    assert api.writes() == [('POST', '/triggers/', {
        'project_id': 882, 'name': 'budget', 'target_type': 'organization', 'target_id': '7',
        'metric_type': 'storage_cost_month', 'operator': 'gte', 'threshold': 50.0,
        'actions': [{'action_type': 'notify', 'notificator_id': 'c-1', 'order': 0, 'enabled': True}],
    }, None)]


def test_bucket_alert_is_unchanged_when_it_matches(run):
    current = {'id': 't-3', 'name': 'assets size', 'target_type': 'object_storage_bucket',
               'target_id': '6f1c1a8e-0d6b-4f0e-9a43-2b7f3c1d9e10', 'target_name': 'assets',
               'metric_type': 'storage_size_gb', 'operator': 'gt', 'threshold': 1048576.0, 'status': 'enabled',
               'actions': [{'action_type': 'notify', 'notificator_id': 'c-1'}]}
    status, result, api = run(cloud_alert, {
        'name': 'assets size', 'target_type': 'object_storage_bucket',
        'target_id': '6f1c1a8e-0d6b-4f0e-9a43-2b7f3c1d9e10', 'metric': 'storage_size_gb', 'operator': 'gt',
        'threshold': 1048576, 'channels': ['ops-slack'],
    }, {
        ('GET', '/triggers/'): [{'id': 't-3', 'name': 'assets size'}],
        ('GET', '/triggers/notificators/'): CHANNELS,
        ('GET', '/triggers/t-3'): current,
    })
    assert status == 'exit' and not result['changed']
    assert result['alert']['target_name'] == 'assets'
    assert api.writes() == []


def test_alert_update_only_sends_changes(run):
    current = {'id': 't-1', 'name': 'cpu', 'threshold': 90.0, 'status': 'triggered', 'metric_type': 'cpu',
               'actions': [{'action_type': 'notify', 'notificator_id': 'c-1'}]}
    status, result, api = run(cloud_alert, {'name': 'cpu', 'threshold': 80, 'enabled': True, 'channels': ['c-1']}, {
        ('GET', '/triggers/'): [{'id': 't-1', 'name': 'cpu'}],
        ('GET', '/triggers/notificators/'): CHANNELS,
        ('GET', '/triggers/t-1'): current,
    })
    assert status == 'exit' and result['changed']
    assert api.writes() == [('PUT', '/triggers/t-1', {'threshold': 80.0}, None)]


def test_channel_with_same_masked_webhook_is_unchanged(run):
    status, result, api = run(cloud_alert_channel, {
        'name': 'ops-slack', 'type': 'slack', 'webhook_url': 'https://hooks.slack.com/services/T0/B0/xyzAbCd',
    }, {('GET', '/triggers/notificators/'): CHANNELS})
    assert status == 'exit' and not result['changed']


def test_channel_type_cannot_change(run):
    status, result, api = run(cloud_alert_channel, {'name': 'ops-slack', 'type': 'email'}, {
        ('GET', '/triggers/notificators/'): CHANNELS,
    })
    assert status == 'fail'
    assert api.writes() == []


def test_create_state_alert_sends_no_condition(run):
    status, result, api = run(cloud_alert, {
        'name': 'k8s memory', 'project_id': 882, 'target_type': 'kubernetes_cluster', 'target_id': 'c-uuid',
        'metric': 'node_memory_pressure', 'channels': ['ops-slack'],
    }, {
        ('GET', '/triggers/'): [],
        ('GET', '/triggers/notificators/'): CHANNELS,
        ('POST', '/triggers/'): {'id': 't-4', 'rule_kind': 'state', 'operator': 'eq', 'threshold': 1.0},
    })
    assert status == 'exit' and result['changed']
    assert api.writes() == [('POST', '/triggers/', {
        'project_id': 882, 'name': 'k8s memory', 'target_type': 'kubernetes_cluster', 'target_id': 'c-uuid',
        'metric_type': 'node_memory_pressure',
        'actions': [{'action_type': 'notify', 'notificator_id': 'c-1', 'order': 0, 'enabled': True}],
    }, None)]


def test_state_alert_is_unchanged_when_it_matches(run):
    current = {'id': 't-4', 'name': 'k8s memory', 'target_type': 'kubernetes_cluster', 'target_id': 'c-uuid',
               'metric_type': 'node_memory_pressure', 'rule_kind': 'state', 'operator': 'eq', 'threshold': 1.0,
               'status': 'enabled', 'actions': [{'action_type': 'notify', 'notificator_id': 'c-1'}]}
    status, result, api = run(cloud_alert, {
        'name': 'k8s memory', 'target_type': 'kubernetes_cluster', 'target_id': 'c-uuid',
        'metric': 'node_memory_pressure', 'channels': ['ops-slack'],
    }, {
        ('GET', '/triggers/'): [{'id': 't-4', 'name': 'k8s memory'}],
        ('GET', '/triggers/notificators/'): CHANNELS,
        ('GET', '/triggers/t-4'): current,
    })
    assert status == 'exit' and not result['changed']
    assert api.writes() == []


def test_new_target_and_signal_are_left_to_the_api(run):
    status, result, api = run(cloud_alert, {
        'name': 'lb conns', 'project_id': 882, 'target_type': 'load_balancer', 'target_id': 'lb-uuid',
        'metric': 'active_connections', 'operator': 'gt', 'threshold': 5000, 'channels': ['ops-slack'],
    }, {
        ('GET', '/triggers/'): [],
        ('GET', '/triggers/notificators/'): CHANNELS,
        ('POST', '/triggers/'): {'id': 't-5'},
    })
    assert status == 'exit' and result['changed']
    assert api.writes()[0][2]['target_type'] == 'load_balancer'
    assert api.writes()[0][2]['threshold'] == 5000.0


PD_KEY = '0123456789abcdef0123456789abcdef'


def test_create_pagerduty_channel_sends_its_options(run):
    status, result, api = run(cloud_alert_channel, {
        'name': 'oncall', 'type': 'pagerduty', 'routing_key': PD_KEY, 'region': 'eu', 'severity': 'critical',
    }, {
        ('GET', '/triggers/notificators/'): [],
        ('POST', '/triggers/notificators/'): {'id': 'c-2', 'signing_secret': None},
    })
    assert status == 'exit' and result['changed']
    assert 'signing_secret' not in result
    assert api.writes() == [('POST', '/triggers/notificators/', {
        'name': 'oncall', 'type': 'pagerduty',
        'config': {'routing_key': PD_KEY, 'region': 'eu', 'severity': 'critical'},
    }, None)]


def test_create_signed_webhook_returns_the_signing_secret_once(run):
    status, result, api = run(cloud_alert_channel, {
        'name': 'hook', 'type': 'signed_webhook', 'webhook_url': 'https://example.com/hook', 'auth_token': 'tok',
    }, {
        ('GET', '/triggers/notificators/'): [],
        ('POST', '/triggers/notificators/'): {'id': 'c-3', 'signing_secret': 'whsec_abc'},
    })
    assert status == 'exit' and result['changed']
    assert result['signing_secret'] == 'whsec_abc'


def test_create_telegram_needs_token_and_chat(run):
    status, result, api = run(cloud_alert_channel, {'name': 'tg', 'type': 'telegram', 'bot_token': '1:abc'}, {
        ('GET', '/triggers/notificators/'): [],
    })
    assert status == 'fail' and 'chat_id' in result['msg']
    assert api.writes() == []


def test_option_of_another_type_fails(run):
    status, result, api = run(cloud_alert_channel, {
        'name': 'oncall', 'type': 'pagerduty', 'routing_key': PD_KEY, 'webhook_url': 'https://example.com/x',
    }, {('GET', '/triggers/notificators/'): []})
    assert status == 'fail' and 'webhook_url' in result['msg']
    assert api.writes() == []


def test_email_channel_still_ignores_webhook_url(run):
    status, result, api = run(cloud_alert_channel, {
        'name': 'mail', 'type': 'email', 'webhook_url': 'https://example.com/x',
    }, {
        ('GET', '/triggers/notificators/'): [],
        ('POST', '/triggers/notificators/'): {'id': 'c-4'},
    })
    assert status == 'exit'
    assert api.writes() == [('POST', '/triggers/notificators/', {'name': 'mail', 'type': 'email', 'config': {}}, None)]


PAGERDUTY = [{'id': 'c-2', 'name': 'oncall', 'type': 'pagerduty', 'enabled': True,
              'config': {'routing_key': '****cdef', 'region': 'us', 'severity': 'auto'}}]


def test_pagerduty_with_same_masked_key_and_default_options_is_unchanged(run):
    status, result, api = run(cloud_alert_channel, {
        'name': 'oncall', 'type': 'pagerduty', 'routing_key': PD_KEY, 'region': 'us', 'severity': 'auto',
    }, {('GET', '/triggers/notificators/'): PAGERDUTY})
    assert status == 'exit' and not result['changed']
    assert api.writes() == []


def test_pagerduty_new_key_and_severity_are_sent(run):
    new_key = 'ffffffffffffffffffffffffffff0000'
    status, result, api = run(cloud_alert_channel, {
        'name': 'oncall', 'routing_key': new_key, 'severity': 'critical',
    }, {
        ('GET', '/triggers/notificators/'): PAGERDUTY,
        ('PUT', '/triggers/notificators/c-2'): {},
    })
    assert status == 'exit' and result['changed']
    assert api.writes() == [('PUT', '/triggers/notificators/c-2', {
        'config': {'routing_key': new_key, 'severity': 'critical'}}, None)]


def test_short_secret_is_masked_with_stars_only(run):
    channels = [{'id': 'c-5', 'name': 'hook', 'type': 'signed_webhook', 'enabled': True,
                 'config': {'webhook_url': 'https://example.com/***hook', 'auth_token': '********', 'severity': 'auto'}}]
    status, result, api = run(cloud_alert_channel, {
        'name': 'hook', 'webhook_url': 'https://example.com/hook', 'auth_token': 'short',
    }, {('GET', '/triggers/notificators/'): channels})
    assert status == 'exit' and not result['changed']


def test_empty_auth_token_removes_it_and_empty_url_is_ignored(run):
    channels = [{'id': 'c-5', 'name': 'hook', 'type': 'signed_webhook', 'enabled': True,
                 'config': {'webhook_url': 'https://example.com/***hook', 'auth_token': '********'}}]
    status, result, api = run(cloud_alert_channel, {
        'name': 'hook', 'webhook_url': '', 'auth_token': '',
    }, {
        ('GET', '/triggers/notificators/'): channels,
        ('PUT', '/triggers/notificators/c-5'): {},
    })
    assert status == 'exit' and result['changed']
    assert api.writes() == [('PUT', '/triggers/notificators/c-5', {'config': {'auth_token': ''}}, None)]
