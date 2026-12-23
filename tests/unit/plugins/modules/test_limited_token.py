# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)
from __future__ import absolute_import, division, print_function
__metaclass__ = type

import pytest

from ansible_collections.cubepathinc.cloud.plugins.modules import (
    availability_group, cdn_zone, cloud_alert, dns_zone, firewall_group, kubernetes_cluster, loadbalancer,
    nat_gateway, network, object_storage_bucket, project, ssh_key, vps)

PROJECTS = ('GET', '/projects/')


def test_vps_absent_not_found_is_ok_without_a_limit(run):
    status, result, api = run(vps, {'name': 'web', 'state': 'absent'}, {PROJECTS: [{'project': {'id': 1}, 'vps': []}]})
    assert status == 'exit'
    assert result == {'changed': False}


def test_vps_absent_not_found_fails_with_a_limited_token(run):
    status, result, api = run(vps, {'name': 'web', 'state': 'absent'}, {PROJECTS: [{'project': {'id': 1}, 'vps': []}]},
                              limited=True)
    assert status == 'fail'
    assert 'outside the projects this API token is limited to' in result['msg']
    assert api.writes() == []


def test_vps_absent_found_is_removed_with_a_limited_token(run):
    projects = {PROJECTS: [{'project': {'id': 1}, 'vps': [{'name': 'web', 'id': 7}]}], ('POST', '/vps/destroy/7'): {}}
    status, result, api = run(vps, {'name': 'web', 'state': 'absent'}, projects, limited=True)
    assert status == 'exit'
    assert result['changed'] is True
    assert api.writes() == [('POST', '/vps/destroy/7', None, None)]


def test_vps_absent_by_id_is_still_destroyed_with_a_limited_token(run):
    projects = {PROJECTS: [], ('POST', '/vps/destroy/7'): {}}
    status, result, api = run(vps, {'name': 'web', 'state': 'absent', 'vps_id': 7}, projects, limited=True)
    assert status == 'exit'
    assert result['changed'] is True


def test_vps_present_in_a_visible_project_is_found_with_a_limited_token(run):
    projects = {PROJECTS: [{'project': {'id': 1}, 'vps': [{'name': 'web', 'id': 7}]}]}
    args = {'name': 'web', 'project_id': 1, 'plan': 'p', 'template': 't', 'location': 'l'}
    status, result, api = run(vps, args, projects, limited=True)
    assert status == 'exit'
    assert result['changed'] is False
    assert api.writes() == []


def test_network_absent_not_found(run):
    args = {'name': 'lan', 'state': 'absent'}
    routes = {PROJECTS: [{'project': {'id': 1}, 'networks': []}]}
    assert run(network, args, routes)[0] == 'exit'
    status, result, api = run(network, args, routes, limited=True)
    assert status == 'fail'
    assert 'Network lan' in result['msg']


@pytest.mark.parametrize('module,args,routes', [
    (project, {'name': 'prod', 'state': 'absent'}, {PROJECTS: []}),
    (ssh_key, {'name': 'k', 'state': 'absent'}, {('GET', '/sshkey/user/sshkeys'): {'sshkeys': []}}),
])
def test_other_lookups_fail_with_a_limited_token_and_pass_without(run, module, args, routes):
    assert run(module, args, routes)[0] == 'exit'
    status, result, api = run(module, args, routes, limited=True)
    assert status == 'fail'
    assert 'was not found, or it is outside the projects' in result['msg']
    assert api.writes() == []


def test_every_top_level_absent_module_imports_the_helper():
    # The 15 modules whose state=absent decides "nothing to remove" from a lookup the token can narrow.
    for module in (availability_group, cdn_zone, cloud_alert, dns_zone, firewall_group, kubernetes_cluster,
                   loadbalancer, nat_gateway, network, object_storage_bucket, project, ssh_key, vps):
        assert hasattr(module, 'exit_absent_unchanged'), module.__name__
