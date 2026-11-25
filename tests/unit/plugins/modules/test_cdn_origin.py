# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)
from __future__ import absolute_import, division, print_function
__metaclass__ = type

from ansible_collections.cubepathinc.cloud.plugins.modules import cdn_origin

ORIGINS = '/cdn/zones/z1/origins'
ORIGIN = {'uuid': 'o1', 'name': 'web', 'health_check_enabled': True, 'health_check_type': 'http',
          'health_status': 'unhealthy', 'health_detail': 'connection refused', 'health_changed_at': '2026-11-25T10:00:00Z'}


def test_create_sends_only_health_fields_the_user_set(run):
    result, out, router = run(cdn_origin, {'zone_uuid': 'z1', 'name': 'web', 'address': 'origin.example.com',
                                           'health_check_type': 'http', 'health_check_expected_status': '200 204'}, {
        ('POST', ORIGINS): ORIGIN,
    })
    assert result == 'exit' and out['changed'] is True
    assert out['origin']['health_detail'] == 'connection refused'
    (_method, _endpoint, data, _params), = router.writes()
    assert data['health_check_type'] == 'http' and data['health_check_expected_status'] == '200 204'
    for field in ('health_check_path', 'health_check_method', 'health_check_interval', 'health_check_threshold'):
        assert field not in data


def test_update_sends_only_given_health_fields(run):
    result, out, router = run(cdn_origin, {'zone_uuid': 'z1', 'origin_uuid': 'o1', 'name': 'web', 'health_check_interval': 30, 'health_check_threshold': 5}, {
        ('PATCH', ORIGINS + '/o1'): ORIGIN,
    })
    assert result == 'exit' and out['changed'] is True
    (_method, _endpoint, data, _params), = router.writes()
    assert data == {'name': 'web', 'weight': 100, 'priority': 1, 'health_check_interval': 30, 'health_check_threshold': 5}


def test_bucket_origin_refuses_health_fields(run):
    result, out, _router = run(cdn_origin, {'zone_uuid': 'z1', 'name': 'assets', 'object_storage_bucket_uuid': 'b1',
                                            'health_check_type': 'http'}, {})
    assert result == 'fail'
