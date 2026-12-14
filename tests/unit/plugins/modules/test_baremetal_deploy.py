# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)
from __future__ import absolute_import, division, print_function
__metaclass__ = type

import pytest

from ansible_collections.cubepathinc.cloud.plugins.modules import baremetal, baremetal_info

ARGS = {'project_id': 1, 'location': 'eu-bcn-1', 'model': 'm1', 'hostname': 'db-01', 'password': 'pw'}
DEPLOY = ('POST', '/baremetal/deploy/1')

PRICES = [
    {'period': 'monthly', 'months': 1, 'price': 100.0, 'setup_fee': 10.0, 'monthly_equivalent': 100.0,
     'discount_percent': 0},
    {'period': 'quarterly', 'months': 3, 'price': 285.0, 'setup_fee': 10.0, 'monthly_equivalent': 95.0,
     'discount_percent': 5},
]


def test_models_carry_prices(run):
    models = {'locations': [{'location_name': 'eu-bcn-1', 'models': [{'model_name': 'm1', 'price': 100.0,
                                                                      'prices': PRICES}]}]}
    status, result, api = run(baremetal_info, {'gather': ['models']}, {('GET', '/baremetal/models'): models})
    assert status == 'exit'
    assert result['models'][0]['models'][0]['prices'] == PRICES


def test_billing_period_default_is_monthly(run):
    status, result, api = run(baremetal, ARGS, {DEPLOY: {'id': 'x'}})
    assert status == 'exit'
    assert api.writes()[0][2]['billing_period'] == 'monthly'
    assert 'payment_method' not in api.writes()[0][2]


@pytest.mark.parametrize('period', ['monthly', 'quarterly', 'semiannually', 'yearly'])
def test_billing_period_is_sent(run, period):
    status, result, api = run(baremetal, dict(ARGS, billing_period=period), {DEPLOY: {'id': 'x'}})
    assert status == 'exit'
    assert result['changed'] is True
    assert api.writes()[0][2]['billing_period'] == period


def test_bad_billing_period_fails(run):
    status, result, api = run(baremetal, dict(ARGS, billing_period='weekly'), {})
    assert status == 'fail'
    assert api.writes() == []


def test_existing_server_is_left_alone(run):
    projects = {('GET', '/projects/'): [{'project': {'id': 1}, 'baremetals': [{'hostname': 'db-01', 'id': 'u'}]}]}
    status, result, api = run(baremetal, dict(ARGS, billing_period='yearly'), projects)
    assert status == 'exit'
    assert result['changed'] is False
    assert api.writes() == []
