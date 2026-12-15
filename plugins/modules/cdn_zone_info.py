#!/usr/bin/python
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)
from __future__ import absolute_import, division, print_function
__metaclass__ = type

DOCUMENTATION = r'''
module: cdn_zone_info
short_description: List CDN zones on CubePath Cloud
description:
    - Retrieve CDN zones from CubePath Cloud.
    - Optionally return the CDN plans, and for I(zone_uuid) its origins, edge rules, WAF rules, cache purges,
      pricing and traffic metrics.
version_added: "1.1.0"
author: CubePath (@cubepath)
extends_documentation_fragment:
    - cubepathinc.cloud.cubepath
options:
    name:
        description: Filter by zone name.
        type: str
    zone_uuid:
        description: Get a specific zone by UUID.
        type: str
    gather:
        description:
            - Extra information to return. Everything but C(plans) needs I(zone_uuid).
            - C(purges) lists the latest 20 cache purges with their progress per edge location.
        type: list
        elements: str
        default: []
        choices: [plans, origins, rules, waf_rules, purges, pricing]
        version_added: "1.5.0"
    rule_uuid:
        description: UUID of an edge rule of I(zone_uuid) to return as RV(rule).
        type: str
        version_added: "1.5.0"
    waf_rule_uuid:
        description: UUID of a WAF rule of I(zone_uuid) to return as RV(waf_rule).
        type: str
        version_added: "1.5.0"
    metrics:
        description:
            - Traffic metrics of I(zone_uuid) to return in RV(metrics).
            - They are read from the public GraphQL API (the same data and the same output as before, with the
              fields of the REST routes). The API token needs the C(cdn:read) scope, and C(top-user-agents) also
              the C(cdn_visitors:view) permission.
        type: list
        elements: str
        choices: [summary, requests, bandwidth, cache, status-codes, top-urls, top-countries, top-asn,
                  top-user-agents, blocked, pops, file-extensions]
        version_added: "1.5.0"
    metrics_minutes:
        description: Look-back window of the metrics in minutes.
        type: int
        default: 60
        version_added: "1.5.0"
    metrics_filters:
        description:
            - Filters applied to the metrics, passed as they are. For example C(country) (ISO codes, comma
              separated), C(asn), C(status), C(status_range) (C(4xx)), C(cache_status) (C(HIT) or C(MISS)),
              C(device_type), C(path_prefix), C(host), C(method), C(pop), C(rule), C(interval_seconds) or C(limit).
            - C(rule) takes uuids of rules of I(zone_uuid) and names of the protections of the system, which are
              sent in lower case. Each uuid is read from the rules of the zone first, and the uuid of a rule of
              another zone fails the module with C(Rule not found), as the API did.
            - C(rule) takes at most 20 entries, a repeated one counting each time, and a longer list fails the module
              before any rule is read, as the API did.
            - C(from) and C(to) (ISO 8601 or Unix seconds) read an absolute window instead of I(metrics_minutes).
            - C(group_by=region) gives C(bandwidth) by region instead of over time, and C(compare=previous_period)
              adds C(previous) and C(delta) to C(summary).
        type: dict
        version_added: "1.5.0"
'''

EXAMPLES = r'''
- name: List CDN zones
  cubepathinc.cloud.cdn_zone_info:
    api_token: "{{ cubepath_token }}"
  register: zones

- name: Rules and last hour traffic summary of a zone
  cubepathinc.cloud.cdn_zone_info:
    api_token: "{{ cubepath_token }}"
    zone_uuid: 9ffd2652-a68c-4cc3-a2b9-06c88e892482
    gather: [rules, waf_rules]
    metrics: [summary, top-urls]
  register: zone
'''

RETURN = r'''
zones:
    description: List of CDN zones.
    type: list
    returned: always
    elements: dict
plans:
    description: CDN plans with prices and limits.
    type: list
    returned: when C(plans) is in I(gather)
    elements: dict
    version_added: "1.5.0"
origins:
    description: Origins of I(zone_uuid).
    type: list
    returned: when C(origins) is in I(gather)
    elements: dict
    version_added: "1.5.0"
rules:
    description: Edge rules of I(zone_uuid).
    type: list
    returned: when C(rules) is in I(gather)
    elements: dict
    version_added: "1.5.0"
waf_rules:
    description: WAF rules of I(zone_uuid).
    type: list
    returned: when C(waf_rules) is in I(gather)
    elements: dict
    version_added: "1.5.0"
purges:
    description: Latest cache purges of I(zone_uuid).
    type: list
    returned: when C(purges) is in I(gather)
    elements: dict
    version_added: "1.5.0"
pricing:
    description: Pricing of I(zone_uuid) (plan, override and effective price per GB).
    type: dict
    returned: when C(pricing) is in I(gather)
    version_added: "1.5.0"
rule:
    description: The edge rule given in I(rule_uuid).
    type: dict
    returned: when I(rule_uuid) is set
    version_added: "1.5.0"
waf_rule:
    description: The WAF rule given in I(waf_rule_uuid).
    type: dict
    returned: when I(waf_rule_uuid) is set
    version_added: "1.5.0"
metrics:
    description:
        - One entry per metric in I(metrics), keyed by metric name.
        - C(domain) is the one of the zone; C(from) and C(to) of a metric other than C(summary) are not read from
          the API. They are the C(from) and C(to) of I(metrics_filters) (C(to) never later than 30 seconds ago, as
          the API cuts it), or the window of I(metrics_minutes) computed on the controller (the last 30 seconds are
          left out, as the API does).
        - C(period_minutes) is I(metrics_minutes), or the length of the C(from)/C(to) window in minutes rounded up.
          C(requests), C(bandwidth), C(cache) and C(file-extensions) have no C(period_minutes), as in the API.
    type: dict
    returned: when I(metrics) is set
    version_added: "1.5.0"
'''

from ansible.module_utils.basic import AnsibleModule
from ansible_collections.cubepathinc.cloud.plugins.module_utils.cubepath_api import CubePathAPI, cubepath_argument_spec
from ansible_collections.cubepathinc.cloud.plugins.module_utils.cubepath_common import as_list
from ansible_collections.cubepathinc.cloud.plugins.module_utils import cubepath_cdn_metrics


def gather_extra(module, api, zone_uuid, zone=None):
    gather = module.params['gather']
    per_zone = [g for g in gather if g != 'plans']
    for opt in ('rule_uuid', 'waf_rule_uuid', 'metrics'):
        if module.params.get(opt):
            per_zone.append(opt)
    if per_zone and not zone_uuid:
        module.fail_json(msg='zone_uuid is required for %s' % ', '.join(per_zone))
    extra = {}
    base = '/cdn/zones/%s' % zone_uuid
    if 'plans' in gather:
        extra['plans'] = as_list(api.get('/cdn/plans'))
    for key, sub in (('origins', 'origins'), ('rules', 'rules'), ('waf_rules', 'waf-rules'), ('purges', 'purge-cache')):
        if key in gather:
            extra[key] = as_list(api.get('%s/%s' % (base, sub)), key)
    if 'pricing' in gather:
        extra['pricing'] = api.get('%s/pricing' % base)
    if module.params.get('rule_uuid'):
        extra['rule'] = api.get('%s/rules/%s' % (base, module.params['rule_uuid']))
    if module.params.get('waf_rule_uuid'):
        extra['waf_rule'] = api.get('%s/waf-rules/%s' % (base, module.params['waf_rule_uuid']))
    if module.params.get('metrics'):
        # The metrics are read from the public GraphQL schema and given in the shape of the old REST routes.
        domain = (zone or {}).get('domain')
        minutes = module.params['metrics_minutes']
        filters = module.params.get('metrics_filters') or {}
        try:
            # A `rule` filter of more than 20 entries, or a rule uuid that is not a rule of the zone, fails here, as
            # the REST routes did.
            cubepath_cdn_metrics.check_rules(api, zone_uuid, filters)
            extra['metrics'] = dict(
                (m, cubepath_cdn_metrics.fetch(api, zone_uuid, domain, m, minutes, filters)) for m in module.params['metrics'])
        except cubepath_cdn_metrics.FilterError as error:
            module.fail_json(msg='API request failed: GET %s/metrics - %s' % (base, error))
    return extra


def main():
    argument_spec = cubepath_argument_spec()
    argument_spec.update(
        name=dict(type='str'),
        zone_uuid=dict(type='str'),
        gather=dict(type='list', elements='str', default=[], choices=['plans', 'origins', 'rules', 'waf_rules', 'purges', 'pricing']),
        rule_uuid=dict(type='str'),
        waf_rule_uuid=dict(type='str'),
        metrics=dict(type='list', elements='str', choices=[
            'summary', 'requests', 'bandwidth', 'cache', 'status-codes', 'top-urls', 'top-countries', 'top-asn',
            'top-user-agents', 'blocked', 'pops', 'file-extensions',
        ]),
        metrics_minutes=dict(type='int', default=60),
        metrics_filters=dict(type='dict'),
    )

    module = AnsibleModule(argument_spec=argument_spec, supports_check_mode=True)
    api = CubePathAPI(module)

    zone_uuid = module.params.get('zone_uuid')
    if zone_uuid:
        result = api.get('/cdn/zones/%s' % zone_uuid)
        extra = gather_extra(module, api, zone_uuid, result)
        module.exit_json(changed=False, zones=[result], **extra)
    extra = gather_extra(module, api, zone_uuid)

    result = api.get('/cdn/zones')
    if isinstance(result, list):
        zones = result
    elif isinstance(result, dict):
        zones = result.get('zones', [])
    else:
        zones = []

    name = module.params.get('name')
    if name:
        zones = [z for z in zones if z.get('name') == name]

    module.exit_json(changed=False, zones=zones, **extra)


if __name__ == '__main__':
    main()
