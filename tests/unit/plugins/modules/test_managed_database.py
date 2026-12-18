# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)
from __future__ import absolute_import, division, print_function
__metaclass__ = type

from ansible_collections.cubepathinc.cloud.plugins.modules import (
    managed_database, managed_database_acl, managed_database_action, managed_database_db, managed_database_info,
    managed_database_topic, managed_database_user,
)

PLANS = [
    {'location_name': 'eu-bcn-1', 'plans': [{'uuid': 'p-bcn', 'name': 'mysql.micro', 'engine': 'mysql'}]},
    {'location_name': 'us-mia-1', 'plans': [{'uuid': 'p-mia', 'name': 'mysql.micro', 'engine': 'mysql'}]},
]
ACTIVE = {'uuid': 'md-1', 'name': 'app-db', 'engine': 'mysql', 'status': 'active', 'replicas': 3,
          'protected': False, 'label': None, 'plan': {'uuid': 'p-bcn'}, 'backup_enabled': True,
          'backup_schedule_cron': '0 4 * * *', 'backup_hour_utc': 4, 'backup_retention_days': 7}


def test_create_resolves_the_plan_of_the_location(run):
    status, result, api = run(managed_database, {
        'name': 'app-db', 'project_id': 882, 'engine': 'mysql', 'version': '8.0.39', 'plan': 'mysql.micro',
        'location': 'eu-bcn-1', 'replicas': 3, 'backup_hour_utc': 3, 'backup_retention_days': 14, 'wait': False,
    }, {
        ('GET', '/managed-databases/'): ([], [{'uuid': 'md-1', 'name': 'app-db'}]),
        ('GET', '/managed-database-plans/'): PLANS,
        ('GET', '/managed-databases/md-1'): dict(ACTIVE, status='provisioning', backup_hour_utc=3, backup_retention_days=14),
    })
    assert status == 'exit' and result['changed']
    assert api.writes() == [('POST', '/managed-databases/', {
        'project_id': 882, 'name': 'app-db', 'engine': 'mysql', 'version': '8.0.39', 'plan_uuid': 'p-bcn',
        'replicas': 3, 'backup': {'hour_utc': 3, 'retention_days': 14},
    }, None)]


def test_ambiguous_plan_name_fails(run):
    status, result, api = run(managed_database, {
        'name': 'app-db', 'project_id': 882, 'engine': 'mysql', 'version': '8.0.39', 'plan': 'mysql.micro',
    }, {('GET', '/managed-databases/'): [], ('GET', '/managed-database-plans/'): PLANS})
    assert status == 'fail' and 'several locations' in result['msg']
    assert api.writes() == []


def test_existing_database_is_left_alone(run):
    status, result, api = run(managed_database, {'name': 'app-db', 'replicas': 3, 'plan': 'p-bcn'}, {
        ('GET', '/managed-databases/'): [{'uuid': 'md-1', 'name': 'app-db'}],
        ('GET', '/managed-database-plans/'): PLANS,
        ('GET', '/managed-databases/md-1'): ACTIVE,
    })
    assert status == 'exit' and not result['changed']
    assert api.writes() == []


def test_scale_and_protect(run):
    status, result, api = run(managed_database, {'name': 'app-db', 'replicas': 5, 'protected': True, 'label': 'prod'}, {
        ('GET', '/managed-databases/'): [{'uuid': 'md-1', 'name': 'app-db'}],
        ('GET', '/managed-databases/md-1'): ACTIVE,
    })
    assert status == 'exit' and result['changed']
    assert api.writes() == [
        ('PATCH', '/managed-databases/md-1', {'label': 'prod'}, None),
        ('POST', '/managed-databases/md-1/protection', {'enabled': True}, None),
        ('POST', '/managed-databases/md-1/scale', {'replicas': 5}, None),
    ]


def test_delete_waits_out_provisioning_and_unprotects(run):
    status, result, api = run(managed_database, {'name': 'app-db', 'state': 'absent', 'protected': False}, {
        ('GET', '/managed-databases/'): ([{'uuid': 'md-1', 'name': 'app-db'}],) * 4 + ([],),
        ('GET', '/managed-databases/md-1'): (dict(ACTIVE, status='provisioning'), dict(ACTIVE, protected=True)),
    })
    assert status == 'exit' and result['changed']
    assert api.writes() == [
        ('POST', '/managed-databases/md-1/protection', {'enabled': False}, None),
        ('DELETE', '/managed-databases/md-1', None, None),
    ]


def test_user_password_is_returned_once(run):
    status, result, api = run(managed_database_user, {'managed_database': 'app-db', 'username': 'app', 'wait': False}, {
        ('GET', '/managed-databases/'): [{'uuid': 'md-1', 'name': 'app-db'}],
        ('GET', '/managed-databases/md-1/users'): ([], [{'uuid': 'u-1', 'username': 'app', 'status': 'pending'}]),
        ('POST', '/managed-databases/md-1/users'): {'uuid': 'u-1', 'password': 'generated-secret'},
    })
    assert status == 'exit' and result['changed'] and result['password'] == 'generated-secret'
    assert api.writes() == [('POST', '/managed-databases/md-1/users', {'username': 'app'}, None)]


def test_logical_database_absent(run):
    status, result, api = run(managed_database_db, {'managed_database': 'md-1', 'name': 'appdb', 'state': 'absent'}, {
        ('GET', '/managed-databases/'): [{'uuid': 'md-1', 'name': 'app-db'}],
        ('GET', '/managed-databases/md-1/databases'): ([{'uuid': 'd-1', 'name': 'appdb', 'status': 'active'}], []),
    })
    assert status == 'exit' and result['changed']
    assert api.writes() == [('DELETE', '/managed-databases/md-1/databases/d-1', None, None)]


def test_configure_sends_params(run):
    status, result, api = run(managed_database_action, {
        'managed_database': 'app-db', 'action': 'configure', 'parameters': {'max_connections': 500}, 'wait': False,
    }, {('GET', '/managed-databases/'): [{'uuid': 'md-1', 'name': 'app-db'}]})
    assert status == 'exit'
    assert api.writes() == [('PATCH', '/managed-databases/md-1/config', {'params': {'max_connections': 500}}, None)]


KAFKA = {'uuid': 'md-k', 'name': 'events', 'engine': 'kafka', 'status': 'active'}
TOPIC = {'uuid': 't-1', 'name': 'orders', 'partitions': 6, 'retention_ms': 604800000, 'retention_bytes': None,
         'cleanup_policy': 'delete', 'max_message_bytes': None, 'status': 'active'}


def test_topic_create_sends_only_the_given_settings(run):
    status, result, api = run(managed_database_topic, {
        'managed_database': 'events', 'name': 'orders', 'partitions': 6, 'retention_ms': 604800000,
    }, {
        ('GET', '/managed-databases/'): [KAFKA],
        ('GET', '/managed-databases/md-k/topics'): ([], [dict(TOPIC, status='pending')], [TOPIC]),
    })
    assert status == 'exit' and result['changed'] and result['topic']['status'] == 'active'
    assert api.writes() == [('POST', '/managed-databases/md-k/topics',
                             {'name': 'orders', 'partitions': 6, 'retention_ms': 604800000}, None)]


def test_topic_create_needs_partitions(run):
    status, result, api = run(managed_database_topic, {'managed_database': 'events', 'name': 'orders'}, {
        ('GET', '/managed-databases/'): [KAFKA], ('GET', '/managed-databases/md-k/topics'): [],
    })
    assert status == 'fail' and 'partitions' in result['msg']
    assert api.writes() == []


def test_topic_unchanged_is_idempotent(run):
    status, result, api = run(managed_database_topic, {
        'managed_database': 'events', 'name': 'orders', 'partitions': 6, 'cleanup_policy': 'delete',
    }, {('GET', '/managed-databases/'): [KAFKA], ('GET', '/managed-databases/md-k/topics'): [TOPIC]})
    assert status == 'exit' and not result['changed']
    assert api.writes() == []


def test_topic_grows_partitions_and_changes_retention(run):
    status, result, api = run(managed_database_topic, {
        'managed_database': 'events', 'name': 'orders', 'partitions': 12, 'retention_ms': 3600000,
    }, {('GET', '/managed-databases/'): [KAFKA], ('GET', '/managed-databases/md-k/topics'): [TOPIC]})
    assert status == 'exit' and result['changed']
    assert api.writes() == [('PATCH', '/managed-databases/md-k/topics/t-1', {'partitions': 12, 'retention_ms': 3600000}, None)]


def test_topic_partitions_never_shrink(run):
    status, result, api = run(managed_database_topic, {'managed_database': 'events', 'name': 'orders', 'partitions': 3}, {
        ('GET', '/managed-databases/'): [KAFKA], ('GET', '/managed-databases/md-k/topics'): [TOPIC],
    })
    assert status == 'fail' and 'only grow' in result['msg']
    assert api.writes() == []


def test_topic_absent_waits_until_gone(run):
    status, result, api = run(managed_database_topic, {'managed_database': 'events', 'name': 'orders', 'state': 'absent'}, {
        ('GET', '/managed-databases/'): [KAFKA],
        ('GET', '/managed-databases/md-k/topics'): ([TOPIC], [dict(TOPIC, status='deleting')], []),
    })
    assert status == 'exit' and result['changed']
    assert api.writes() == [('DELETE', '/managed-databases/md-k/topics/t-1', None, None)]


def test_topic_check_mode_writes_nothing(run):
    status, result, api = run(managed_database_topic, {
        'managed_database': 'events', 'name': 'orders', 'partitions': 6, '_ansible_check_mode': True,
    }, {('GET', '/managed-databases/'): [KAFKA], ('GET', '/managed-databases/md-k/topics'): []})
    assert status == 'exit' and result['changed']
    assert api.writes() == []


USERS = [{'uuid': 'u-1', 'username': 'billing', 'status': 'active'}]
RULE = {'uuid': 'a-1', 'user_uuid': 'u-1', 'role': 'consumer', 'topic_pattern_type': 'literal',
        'topic_pattern': 'orders', 'group_pattern_type': None, 'group_pattern': None, 'status': 'active'}


def test_acl_create_with_groups(run):
    status, result, api = run(managed_database_acl, {
        'managed_database': 'events', 'user': 'billing', 'role': 'consumer', 'topic_pattern': 'orders',
        'group_pattern_type': 'prefixed', 'group_pattern': 'billing-',
    }, {
        ('GET', '/managed-databases/'): [KAFKA],
        ('GET', '/managed-databases/md-k/users'): USERS,
        ('GET', '/managed-databases/md-k/acls'): ([], [dict(RULE, group_pattern_type='prefixed', group_pattern='billing-')]),
    })
    assert status == 'exit' and result['changed']
    assert api.writes() == [('POST', '/managed-databases/md-k/acls', {
        'user_uuid': 'u-1', 'role': 'consumer', 'topic_pattern_type': 'literal', 'topic_pattern': 'orders',
        'group_pattern_type': 'prefixed', 'group_pattern': 'billing-',
    }, None)]


def test_acl_existing_rule_is_left_alone(run):
    status, result, api = run(managed_database_acl, {
        'managed_database': 'events', 'user': 'u-1', 'role': 'consumer', 'topic_pattern': 'orders',
        'group_pattern_type': 'literal', 'group_pattern': 'orders',
    }, {
        ('GET', '/managed-databases/'): [KAFKA],
        ('GET', '/managed-databases/md-k/users'): USERS,
        ('GET', '/managed-databases/md-k/acls'): [RULE],
    })
    assert status == 'exit' and not result['changed']
    assert api.writes() == []


def test_acl_other_groups_on_an_existing_rule_fail(run):
    status, result, api = run(managed_database_acl, {
        'managed_database': 'events', 'user': 'billing', 'role': 'consumer', 'topic_pattern': 'orders',
        'group_pattern_type': 'prefixed', 'group_pattern': 'billing-',
    }, {
        ('GET', '/managed-databases/'): [KAFKA],
        ('GET', '/managed-databases/md-k/users'): USERS,
        ('GET', '/managed-databases/md-k/acls'): [RULE],
    })
    assert status == 'fail' and 'delete it' in result['msg']
    assert api.writes() == []


def test_acl_absent(run):
    status, result, api = run(managed_database_acl, {
        'managed_database': 'events', 'user': 'billing', 'role': 'consumer', 'topic_pattern': 'orders', 'state': 'absent',
    }, {
        ('GET', '/managed-databases/'): [KAFKA],
        ('GET', '/managed-databases/md-k/users'): USERS,
        ('GET', '/managed-databases/md-k/acls'): ([RULE], []),
    })
    assert status == 'exit' and result['changed']
    assert api.writes() == [('DELETE', '/managed-databases/md-k/acls/a-1', None, None)]


def test_acl_unknown_user_fails(run):
    status, result, api = run(managed_database_acl, {
        'managed_database': 'events', 'user': 'nobody', 'role': 'producer', 'topic_pattern': '*',
    }, {('GET', '/managed-databases/'): [KAFKA], ('GET', '/managed-databases/md-k/users'): USERS})
    assert status == 'fail' and 'not found' in result['msg']


CH_USER = {'uuid': 'u-2', 'username': 'reporting', 'status': 'active', 'access_level': 'write', 'database_scope': None}


def test_user_create_sends_level_and_scope(run):
    status, result, api = run(managed_database_user, {
        'managed_database': 'app-db', 'username': 'reporting', 'access_level': 'read',
        'database_scope': ['events', 'sessions'], 'wait': False,
    }, {
        ('GET', '/managed-databases/'): [{'uuid': 'md-1', 'name': 'app-db'}],
        ('GET', '/managed-databases/md-1/users'): ([], [CH_USER]),
        ('POST', '/managed-databases/md-1/users'): {'uuid': 'u-2', 'password': 'x'},
    })
    assert status == 'exit' and result['changed']
    assert api.writes() == [('POST', '/managed-databases/md-1/users', {
        'username': 'reporting', 'access_level': 'read', 'database_scope': ['events', 'sessions'],
    }, None)]


def test_user_level_and_scope_are_updated_in_place(run):
    status, result, api = run(managed_database_user, {
        'managed_database': 'app-db', 'username': 'reporting', 'access_level': 'read', 'database_scope': [],
    }, {
        ('GET', '/managed-databases/'): [{'uuid': 'md-1', 'name': 'app-db'}],
        ('GET', '/managed-databases/md-1/users'): [dict(CH_USER, database_scope=['events'])],
    })
    assert status == 'exit' and result['changed']
    assert api.writes() == [('PATCH', '/managed-databases/md-1/users/u-2', {
        'access_level': 'read', 'database_scope': None}, None)]


def test_user_unchanged_level_is_idempotent(run):
    status, result, api = run(managed_database_user, {
        'managed_database': 'app-db', 'username': 'reporting', 'access_level': 'write', 'database_scope': [],
    }, {
        ('GET', '/managed-databases/'): [{'uuid': 'md-1', 'name': 'app-db'}],
        ('GET', '/managed-databases/md-1/users'): [CH_USER],
    })
    assert status == 'exit' and not result['changed']
    assert api.writes() == []


def test_allowed_cidrs_are_normalized_and_compared(run):
    current = dict(ACTIVE, allowed_cidrs=['203.0.113.0/24', '198.51.100.7/32'])
    routes = {
        ('GET', '/managed-databases/'): [{'uuid': 'md-1', 'name': 'app-db'}],
        ('GET', '/managed-databases/md-1'): current,
    }
    status, result, api = run(managed_database, {
        'name': 'app-db', 'allowed_cidrs': ['203.0.113.9/24', '198.51.100.7'],
    }, routes)
    assert status == 'exit' and not result['changed']
    assert api.writes() == []

    status, result, api = run(managed_database, {'name': 'app-db', 'allowed_cidrs': ['192.0.2.1']}, routes)
    assert result['changed']
    assert api.writes() == [('PATCH', '/managed-databases/md-1', {'allowed_cidrs': ['192.0.2.1/32']}, None)]


def test_empty_allowed_cidrs_is_refused_and_opens_nothing(run):
    routes = {
        ('GET', '/managed-databases/'): [{'uuid': 'md-1', 'name': 'app-db'}],
        ('GET', '/managed-databases/md-1'): dict(ACTIVE, allowed_cidrs=['203.0.113.0/24']),
    }
    status, result, api = run(managed_database, {'name': 'app-db', 'allowed_cidrs': []}, routes)
    assert status == 'fail' and 'open_to_any_address' in result['msg']
    assert api.writes() == []


def test_open_to_any_address_removes_the_allowed_networks(run):
    routes = {
        ('GET', '/managed-databases/'): [{'uuid': 'md-1', 'name': 'app-db'}],
        ('GET', '/managed-databases/md-1'): dict(ACTIVE, allowed_cidrs=['203.0.113.0/24']),
    }
    status, result, api = run(managed_database, {'name': 'app-db', 'open_to_any_address': True}, routes)
    assert result['changed']
    assert api.writes() == [('PATCH', '/managed-databases/md-1', {'allowed_cidrs': None}, None)]

    routes[('GET', '/managed-databases/md-1')] = dict(ACTIVE, allowed_cidrs=None)
    status, result, api = run(managed_database, {'name': 'app-db', 'open_to_any_address': True}, routes)
    assert status == 'exit' and not result['changed']
    assert api.writes() == []


def test_open_to_any_address_cannot_go_with_allowed_cidrs(run):
    routes = {('GET', '/managed-databases/'): [{'uuid': 'md-1', 'name': 'app-db'}]}
    status, result, api = run(
        managed_database, {'name': 'app-db', 'allowed_cidrs': ['192.0.2.1'], 'open_to_any_address': True}, routes
    )
    assert status == 'fail' and 'mutually exclusive' in result['msg']
    assert api.writes() == []


def test_create_sends_allowed_cidrs(run):
    status, result, api = run(managed_database, {
        'name': 'ch', 'project_id': 1, 'engine': 'clickhouse', 'version': '1', 'plan': 'p-ch',
        'allowed_cidrs': ['203.0.113.0/24'], 'wait': False,
    }, {
        ('GET', '/managed-databases/'): ([], [{'uuid': 'md-1', 'name': 'ch'}]),
        ('GET', '/managed-database-plans/'): [{'location_name': 'eu-bcn-1', 'plans': [{'uuid': 'p-ch', 'name': 'ch.small'}]}],
        ('GET', '/managed-databases/md-1'): dict(ACTIVE, status='provisioning', plan={'uuid': 'p-ch'}, allowed_cidrs=['203.0.113.0/24']),
    })
    assert status == 'exit' and result['changed']
    assert api.writes()[0][2]['allowed_cidrs'] == ['203.0.113.0/24']


def _db_routes(current):
    return {
        ('GET', '/managed-databases/'): [{'uuid': 'md-1', 'name': 'app-db'}],
        ('GET', '/managed-databases/md-1'): current,
    }


def test_allowed_cidr_lists_are_compared_as_a_set(run):
    current = dict(ACTIVE, allowed_cidrs=['203.0.113.0/24'], allowed_cidr_lists=['l-1', 'l-2'],
                   allowed_cidrs_effective=['198.51.100.0/24', '203.0.113.0/24'])
    status, result, api = run(managed_database, {'name': 'app-db', 'allowed_cidr_lists': ['l-2', 'l-1', 'l-1']}, _db_routes(current))
    assert status == 'exit' and not result['changed']
    assert api.writes() == []

    status, result, api = run(managed_database, {'name': 'app-db', 'allowed_cidr_lists': ['l-1', 'l-3']}, _db_routes(current))
    assert result['changed']
    assert api.writes() == [('PATCH', '/managed-databases/md-1', {'allowed_cidr_lists': ['l-1', 'l-3']}, None)]


def test_allowed_cidr_lists_keep_the_typed_networks_when_omitted(run):
    current = dict(ACTIVE, allowed_cidrs=['203.0.113.0/24'], allowed_cidr_lists=['l-1'])
    status, result, api = run(managed_database, {'name': 'app-db', 'allowed_cidrs': ['203.0.113.0/24']}, _db_routes(current))
    assert status == 'exit' and not result['changed']
    assert api.writes() == []


def test_empty_allowed_cidrs_is_fine_when_lists_restrict_the_database(run):
    current = dict(ACTIVE, allowed_cidrs=['203.0.113.0/24'], allowed_cidr_lists=['l-1'])
    status, result, api = run(managed_database, {'name': 'app-db', 'allowed_cidrs': []}, _db_routes(current))
    assert result['changed']
    assert api.writes() == [('PATCH', '/managed-databases/md-1', {'allowed_cidrs': []}, None)]

    status, result, api = run(managed_database, {'name': 'app-db', 'allowed_cidrs': [], 'allowed_cidr_lists': ['l-1']},
                              _db_routes(dict(ACTIVE, allowed_cidrs=None, allowed_cidr_lists=['l-1'])))
    assert status == 'exit' and not result['changed']
    assert api.writes() == []


def test_removing_the_only_restriction_is_refused(run):
    current = dict(ACTIVE, allowed_cidrs=None, allowed_cidr_lists=['l-1'])
    status, result, api = run(managed_database, {'name': 'app-db', 'allowed_cidr_lists': []}, _db_routes(current))
    assert status == 'fail' and 'open_to_any_address' in result['msg']
    assert api.writes() == []

    current = dict(ACTIVE, allowed_cidrs=['203.0.113.0/24'], allowed_cidr_lists=['l-1'])
    status, result, api = run(managed_database, {'name': 'app-db', 'allowed_cidr_lists': []}, _db_routes(current))
    assert result['changed']
    assert api.writes() == [('PATCH', '/managed-databases/md-1', {'allowed_cidr_lists': None}, None)]


def test_open_to_any_address_removes_the_lists_too(run):
    current = dict(ACTIVE, allowed_cidrs=None, allowed_cidr_lists=['l-1'])
    status, result, api = run(managed_database, {'name': 'app-db', 'open_to_any_address': True}, _db_routes(current))
    assert result['changed']
    assert api.writes() == [('PATCH', '/managed-databases/md-1', {'allowed_cidrs': None, 'allowed_cidr_lists': None}, None)]


def test_open_to_any_address_cannot_go_with_allowed_cidr_lists(run):
    status, result, api = run(managed_database, {'name': 'app-db', 'allowed_cidr_lists': ['l-1'], 'open_to_any_address': True},
                              {('GET', '/managed-databases/'): [{'uuid': 'md-1', 'name': 'app-db'}]})
    assert status == 'fail' and 'mutually exclusive' in result['msg']
    assert api.writes() == []


def test_create_sends_allowed_cidr_lists(run):
    status, result, api = run(managed_database, {
        'name': 'ch', 'project_id': 1, 'engine': 'clickhouse', 'version': '1', 'plan': 'p-ch',
        'allowed_cidrs': [], 'allowed_cidr_lists': ['l-2', 'l-1'], 'wait': False,
    }, {
        ('GET', '/managed-databases/'): ([], [{'uuid': 'md-1', 'name': 'ch'}]),
        ('GET', '/managed-database-plans/'): [{'location_name': 'eu-bcn-1', 'plans': [{'uuid': 'p-ch', 'name': 'ch.small'}]}],
        ('GET', '/managed-databases/md-1'): dict(ACTIVE, status='provisioning', plan={'uuid': 'p-ch'}, allowed_cidr_lists=['l-1', 'l-2']),
    })
    assert status == 'exit' and result['changed']
    body = api.writes()[0][2]
    assert body['allowed_cidr_lists'] == ['l-1', 'l-2'] and 'allowed_cidrs' not in body


def test_scale_down_confirmation_is_sent(run):
    status, result, api = run(managed_database, {
        'name': 'events', 'replicas': 1, 'confirm_data_redundancy_loss': True, 'wait': False,
    }, {
        ('GET', '/managed-databases/'): [{'uuid': 'md-k', 'name': 'events'}],
        ('GET', '/managed-databases/md-k'): dict(KAFKA, replicas=3, plan={'uuid': 'p'}),
    })
    assert status == 'exit' and result['changed']
    assert api.writes() == [('POST', '/managed-databases/md-k/scale',
                             {'replicas': 1, 'confirm_data_redundancy_loss': True}, None)]


def test_backup_policy_is_sent_as_hour_and_retention(run):
    routes = {
        ('GET', '/managed-databases/'): [{'uuid': 'md-1', 'name': 'app-db'}],
        ('GET', '/managed-databases/md-1'): ACTIVE,
    }
    status, result, api = run(managed_database, {'name': 'app-db', 'backup_hour_utc': 4, 'backup_retention_days': 7}, routes)
    assert status == 'exit' and not result['changed']
    assert api.writes() == []

    status, result, api = run(managed_database, {'name': 'app-db', 'backup_hour_utc': 0, 'backup_retention_days': 20}, routes)
    assert result['changed']
    assert api.writes() == [('PATCH', '/managed-databases/md-1', {'backup': {'hour_utc': 0, 'retention_days': 20}}, None)]

    status, result, api = run(managed_database, {'name': 'app-db', 'backup_retention_days': 10}, routes)
    assert api.writes() == [('PATCH', '/managed-databases/md-1', {'backup': {'retention_days': 10}}, None)]


def test_create_without_backup_options_sends_no_backup(run):
    status, result, api = run(managed_database, {
        'name': 'app-db', 'project_id': 882, 'engine': 'mysql', 'version': '8.0.39', 'plan': 'mysql.micro',
        'location': 'eu-bcn-1', 'wait': False,
    }, {
        ('GET', '/managed-databases/'): ([], [{'uuid': 'md-1', 'name': 'app-db'}]),
        ('GET', '/managed-database-plans/'): PLANS,
        ('GET', '/managed-databases/md-1'): dict(ACTIVE, status='provisioning'),
    })
    assert 'backup' not in api.writes()[0][2]


def test_the_old_backup_options_are_gone(run):
    for old in ({'backup_schedule': '0 3 * * *'}, {'backup_enabled': True}):
        status, result, api = run(managed_database, dict({'name': 'app-db'}, **old), {})
        assert status == 'fail' and 'Unsupported parameters' in result['msg']
        assert api.calls == []


def test_info_credentials_has_the_schema_registry_url(run):
    kafka = {
        'host': 'k1.example', 'port': 9092, 'username': 'admin', 'password': 'x', 'uri': 'k1.example:9092',
        'endpoints': [
            {'name': 'bootstrap', 'role': 'bootstrap', 'protocol': 'kafka', 'host': 'k1.example', 'port': 9092, 'tls': True},
            {'name': 'schema-registry', 'role': 'schema_registry', 'protocol': 'https', 'host': 'k1.example',
             'port': 8081, 'tls': True},
        ],
        'connection_options': {},
    }
    routes = {
        ('GET', '/managed-databases/'): [{'uuid': 'md-1', 'name': 'events'}],
        ('GET', '/managed-databases/md-1'): dict(ACTIVE, name='events'),
        ('GET', '/managed-databases/md-1/credentials'): kafka,
        # the health and nodes blocks of the detail come from GraphQL
        ('POST', '/graphql'): {'managedDatabase': {'engineVersion': None, 'metricsAvailable': True, 'health': None,
                                                   'nodes': []}},
    }
    status, result, api = run(managed_database_info, {'managed_database': 'events', 'gather': ['credentials']}, routes)
    assert status == 'exit' and result['credentials']['schema_registry_url'] == 'https://k1.example:8081'

    routes[('GET', '/managed-databases/md-1/credentials')] = dict(kafka, endpoints=kafka['endpoints'][:1])
    status, result, api = run(managed_database_info, {'managed_database': 'events', 'gather': ['credentials']}, routes)
    assert result['credentials']['schema_registry_url'] is None
