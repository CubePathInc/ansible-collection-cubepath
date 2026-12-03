# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)
from __future__ import absolute_import, division, print_function
__metaclass__ = type

from ansible_collections.cubepathinc.cloud.plugins.modules import cdn_waf_rule, cdn_zone, cdn_zone_info

ZONES = '/cdn/zones'
RULES = '/cdn/zones/z1/waf-rules'
ZONE = {'uuid': 'z1', 'name': 'my-cdn', 'bot_protection': {'mode': 'off', 'ai_crawlers': 'allow', 'available': True, 'log_available': False},
        'security': {'level': 'off', 'level_effective': 'off', 'available': True, 'lists': {}}}


def test_zone_update_sends_only_the_protection_keys_that_differ(run):
    result, out, router = run(cdn_zone, {'name': 'my-cdn', 'plan': 'cdn.starter', 'bot_protection': {'mode': 'challenge', 'ai_crawlers': 'allow'},
                                         'security_level': 'medium'}, {
        ('GET', ZONES): [ZONE],
        ('PATCH', ZONES + '/z1'): ZONE,
    })
    assert result == 'exit' and out['changed'] is True
    (_method, _endpoint, data, _params), = router.writes()
    assert data == {'bot_protection': {'mode': 'challenge'}, 'security': {'level': 'medium'}}


def test_zone_update_is_idempotent_for_protection(run):
    zone = dict(ZONE, bot_protection={'mode': 'block', 'ai_crawlers': 'block'}, security={'level': 'high'})
    result, out, router = run(cdn_zone, {'name': 'my-cdn', 'plan': 'cdn.starter', 'bot_protection': {'mode': 'block'}, 'security_level': 'high'}, {
        ('GET', ZONES): [zone],
    })
    assert result == 'exit' and out['changed'] is False
    assert router.writes() == []


def test_zone_without_protection_params_sends_nothing_new(run):
    result, out, router = run(cdn_zone, {'name': 'my-cdn', 'plan': 'cdn.starter'}, {('GET', ZONES): [ZONE]})
    assert result == 'exit' and out['changed'] is False
    assert router.writes() == []


def test_zone_create_then_sets_protection(run):
    result, out, router = run(cdn_zone, {'name': 'new', 'plan': 'cdn.starter', 'security_level': 'low'}, {
        ('GET', ZONES): [],
        ('POST', ZONES): {'uuid': 'z2'},
        ('PATCH', ZONES + '/z2'): {'uuid': 'z2'},
    })
    assert result == 'exit' and out['changed'] is True
    (post, patch) = router.writes()
    assert post[2] == {'name': 'new', 'plan_name': 'cdn.starter'}
    assert patch[1] == ZONES + '/z2' and patch[2] == {'security': {'level': 'low'}}


def test_firewall_rule_action_goes_into_action_config(run):
    result, out, router = run(cdn_waf_rule, {'zone_uuid': 'z1', 'name': 'ch', 'rule_type': 'firewall_asn', 'action': 'challenge',
                                             'action_config': {'block_asns': [14061]}}, {('POST', RULES): {'uuid': 'r1'}})
    assert result == 'exit'
    (_m, _e, data, _p), = router.writes()
    assert data['action_config'] == {'block_asns': [14061], 'action': 'challenge'}
    assert 'action' not in data


def test_firewall_rule_action_config_action_wins(run):
    result, out, router = run(cdn_waf_rule, {'zone_uuid': 'z1', 'name': 'ch', 'rule_type': 'firewall_ip', 'action': 'allow',
                                             'action_config': {'allow_ips': [], 'block_ips': ['203.0.113.7'], 'action': 'challenge'}},
                              {('POST', RULES): {'uuid': 'r1'}})
    (_m, _e, data, _p), = router.writes()
    assert data['action_config']['action'] == 'challenge'


def test_allow_is_refused_for_user_agent_rules(run):
    result, out, router = run(cdn_waf_rule, {'zone_uuid': 'z1', 'name': 'ua', 'rule_type': 'firewall_ua', 'action': 'allow'}, {})
    assert result == 'fail' and router.writes() == []


def test_log_is_refused_for_firewall_rules(run):
    result, out, router = run(cdn_waf_rule, {'zone_uuid': 'z1', 'name': 'ip', 'rule_type': 'firewall_ip', 'action': 'log'}, {})
    assert result == 'fail' and router.writes() == []


def test_other_rule_types_keep_the_legacy_body(run):
    result, out, router = run(cdn_waf_rule, {'zone_uuid': 'z1', 'name': 'rl', 'rule_type': 'rate_limit', 'config': {'requests_per_second': 100}},
                              {('POST', RULES): {'uuid': 'r1'}})
    (_m, _e, data, _p), = router.writes()
    assert data == {'name': 'rl', 'rule_type': 'rate_limit', 'action': 'block', 'priority': 100, 'enabled': True,
                    'config': {'requests_per_second': 100}}


def test_bypass_rule_carries_the_new_skips(run):
    result, out, router = run(cdn_waf_rule, {'zone_uuid': 'z1', 'name': 'api', 'rule_type': 'bypass',
                                             'action_config': {'skip': ['bot_protection', 'reputation']}}, {('POST', RULES): {'uuid': 'r1'}})
    (_m, _e, data, _p), = router.writes()
    assert data['action_config'] == {'skip': ['bot_protection', 'reputation']}


def test_zone_info_gathers_cache_limits(run):
    result, out, router = run(cdn_zone_info, {'zone_uuid': 'z1', 'gather': ['cache_limits'], 'metrics': ['top-ja4']}, {
        ('GET', ZONES + '/z1'): ZONE,
        ('GET', ZONES + '/z1/cache-limits'): {'max_object_bytes': None, 'cache_rules': {'max': 5, 'used': 1}},
        ('GET', ZONES + '/z1/metrics/top-ja4'): {'data': []},
    })
    assert result == 'exit'
    assert out['cache_limits']['cache_rules']['used'] == 1
    assert out['metrics']['top-ja4'] == {'data': []}
