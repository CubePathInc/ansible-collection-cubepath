# CubePath Cloud Ansible Collection

Ansible collection for managing CubePath Cloud infrastructure resources including VPS, baremetal servers, Kubernetes, managed databases, networks, DNS, load balancers, CDN, DDoS mitigation, and more.

## Installation

Install the collection from this repository:

```bash
ansible-galaxy collection install git+https://github.com/CubePathInc/ansible-collection-cubepath.git
```

To pin a release, append its tag: `git+https://github.com/CubePathInc/ansible-collection-cubepath.git,v2.0.0`.

## Authentication

All modules require a CubePath API token. You can provide it via:

- Module parameter: `api_token`
- Environment variable: `CUBEPATH_API_TOKEN`

Every request, REST or GraphQL, carries `User-Agent: CubePathAnsible/<version>` and
`X-CubePath-Client: cubepath-ansible/<version>`.

### API tokens limited to projects (since 2.7.0)

An API token can be limited to some projects of the organization (a project collaborator's token always is). The collection works with it, with these differences:

- A resource of a project outside the token gets the same 404 as one that does not exist, so a 404 can also mean "not in the projects of this token". When the API tells the module the token is limited (the `X-CubePath-Limited: projects` header, which comes on every answer), the error of a 403 or 404 says so.
- `state=absent` does not report "ok, nothing to change" when the resource is not found and the token is limited: it fails, because the resource may exist outside the projects of the token and would not be removed. This covers every module whose `absent` decides from a lookup the token can narrow: `vps`, `network`, `project`, `ssh_key`, `dns_zone`, `cdn_zone`, `firewall_group`, `loadbalancer`, `nat_gateway`, `kubernetes_cluster`, `managed_database`, `availability_group`, `cloud_alert`, `object_storage_bucket` and `object_storage_access_key`. With an unlimited token nothing changes. Passing the id (`vps_id`, `network_id`...) skips the lookup, as before.
- The routes of the organization answer 403 to any limited token: `floating_ip`, `floating_ip_reverse_dns`, `cloud_alert_channel`, `ddos_prefix_list`, `project` (create, rename, delete), the object storage event destinations, rules and replication grants. Use a token that is not limited for them.
- A module that creates something needs `project_id` (or the project of the parent resource); a limited token never has a "default project".

### GraphQL reads (since 2.4.0)

The traffic, usage and metrics reads of five info modules go to the public GraphQL API (`POST /graphql`, the same API
token) instead of the REST routes they used before. Options and output are the same; a failure ends the task with
the message of the API (there is no fallback to the REST route, except for the four blocks of the managed database
detail, below). The token needs the scope of the data:

| Module and option | GraphQL fields | Scope |
|---|---|---|
| `cdn_zone_info` `metrics` | `cdnSummary`, `cdnRequests`, `cdnBandwidth`, `cdnBandwidthByRegion`, `cdnCache`, `cdnStatusCodes`, `cdnTopUrls`, `cdnTopCountries`, `cdnTopAsns`, `cdnTopUserAgents`, `cdnBlocked`, `cdnPops`, `cdnFileExtensions` | `cdn:read` (`top-user-agents` also needs the `cdn_visitors:view` permission) |
| `ddos_traffic_info` | `ddosTrafficCapture`, `ddosTrafficStats` | `ddos:read` (packets: at most 20000 per query) |
| `kubernetes_info` `metrics`, `node_metrics` | `kubernetesCluster { metrics, nodes { metrics, vps { metrics } } }` | `kubernetes:read` |
| `managed_database_info` `metrics`, and `engine_version`, `health`, `metrics_available`, `nodes` of `managed_database` | `managedDatabase { metrics, engineVersion, metricsAvailable, health, nodes }` | `managed_database:read` |
| `object_storage_info` `usage` | `objectStorageUsage` | `object_storage:read` |

The data of a metric that GraphQL does not carry is rebuilt as the REST route did: `domain` comes from the zone;
`from`/`to` of the metrics other than `summary` are the `from`/`to` of `metrics_filters` (`to` never later than 30
seconds ago), and for `metrics_minutes` they are computed from the clock of the controller on a 30-second mark (the
last 30 seconds are left out), so they can be up to a minute off the window the API read; `period_minutes` is
`metrics_minutes`, or the length of `from`/`to` in minutes rounded up, and only the metrics that had it in REST give it
(`requests`, `bandwidth`, `cache` and `file-extensions` have none); `cache` has a bucket only for the times with HIT or
MISS requests; `country_name` of `top-countries` is the country code; a figure REST gave as a decimal number (the
rates of `summary`, also in `previous` and `delta`, the values of `requests` and `bandwidth`, the hit rates of `cache`
and `cache_hit_pct` of `pops`) is one also when it is whole (`0.0`, `28.0`, not `0` and `28`). The `rule` filter works
as in REST: it takes at most 20 entries, a repeated one counting each time, and a longer list fails the task with
`The rule filter takes at most 20 values` before any rule is read; the names of the system go in lower case (`BF_JS` is
`bf_js`), and each rule uuid is read from the rules of the zone before the metrics
(`GET /cdn/zones/{zone}/rules/{rule}`), so the uuid of a rule of another zone fails the task with `Rule not found`.
`object_storage_info` `usage` keeps its keys, and whole numbers come without a decimal part
(`2160`, not `2160.0`). `ddos_attack_info` still reads the
traffic graph of an attack through REST: it is not data of the platform (it comes from an external API) and the
GraphQL API has no field for it.

`managed_database_info`: the rest of the detail (name, plan, endpoint, backups) stays REST and the four blocks of the
metrics store are put over it, with the same keys; `health.details` holds only the keys the engine has. If that GraphQL
read fails (an outage, a 429, a token without the scope), the task warns and keeps the four blocks of the REST detail,
so a play that reads the credentials, users, databases or configuration does not depend on GraphQL. `time_range` is one of
`1h 3h 6h 12h 24h 3d 7d 30d` (REST took any `<n>h` or `<n>d`; another value fails before the request) and the result of
`metrics` has `step`. With the metrics store down the task fails (`METRICS_UNAVAILABLE`), where REST answered empty series.
`kubernetes_info` `metrics` and `node_metrics` fail the same way with the metrics store down (`METRICS_UNAVAILABLE`),
where REST answered 200 with empty series.

## Modules

### Compute
- `cubepathinc.cloud.vps` - Create/destroy VPS instances
- `cubepathinc.cloud.vps_info` - List VPS instances
- `cubepathinc.cloud.vps_power` - Manage VPS power state
- `cubepathinc.cloud.vps_action` - Resize, reinstall, change password, update, protect, move, SSH keys and private network of a VPS
- `cubepathinc.cloud.vps_backup` - Take, restore or delete VPS backups
- `cubepathinc.cloud.vps_backup_settings` - Configure automatic VPS backups
- `cubepathinc.cloud.vps_backup_info` - List VPS backups and backup settings
- `cubepathinc.cloud.vps_iso` - Mount or unmount an ISO on a VPS
- `cubepathinc.cloud.vps_iso_info` - List the ISOs available to a VPS
- `cubepathinc.cloud.vps_firewall_groups` - Assign firewall groups to a VPS
- `cubepathinc.cloud.availability_group` - Manage availability groups and their VPS
- `cubepathinc.cloud.availability_group_info` - List availability groups
- `cubepathinc.cloud.baremetal` - Deploy baremetal servers, paying 1, 3, 6 or 12 months up front with `billing_period` (card only; the period is used when the server is created)
- `cubepathinc.cloud.baremetal_info` - List baremetal servers, models (with `prices` per billing period), installable OS and KVM access
- `cubepathinc.cloud.baremetal_power` - Manage baremetal power state
- `cubepathinc.cloud.baremetal_action` - Reinstall, rescue, reset BMC, update, protect, move, SSH keys and private network of a baremetal server

A baremetal server is named by its uuid: `baremetal_id` of these modules and of `floating_ip`, and the baremetal
target of `network_route`, `network_bgp_peer`, `loadbalancer_target` and `cloud_alert`, take the uuid, and the
inventory sets `cubepath_id` (and `cubepath_uuid`) of a baremetal host to it. **Breaking change (unreleased):**
the API no longer knows server numbers, so a playbook that passes a number now fails before any request with
`must be the baremetal server uuid`; use the uuid shown in the dashboard or returned as `id`.

### Kubernetes
- `cubepathinc.cloud.kubernetes_cluster` - Manage Kubernetes clusters
- `cubepathinc.cloud.kubernetes_node_pool` - Manage node pools
- `cubepathinc.cloud.kubernetes_addon` - Install or uninstall catalog addons
- `cubepathinc.cloud.kubernetes_info` - List clusters, versions, plans and addons; kubeconfig and metrics

### Managed Databases
- `cubepathinc.cloud.managed_database` - Manage MySQL, PostgreSQL, Valkey, ClickHouse and Apache Kafka databases (create, scale, allowed networks, protect, delete)
- `cubepathinc.cloud.managed_database_db` - Manage logical databases
- `cubepathinc.cloud.managed_database_user` - Manage database users, their access level and databases (the password is returned only on create)
- `cubepathinc.cloud.managed_database_topic` - Manage Apache Kafka topics
- `cubepathinc.cloud.managed_database_acl` - Manage Apache Kafka access rules
- `cubepathinc.cloud.managed_database_action` - Rotate the admin password or change configuration parameters
- `cubepathinc.cloud.managed_database_info` - List databases, engines and plans; credentials with their endpoints (and the Schema Registry URL of an Apache Kafka database), topics, rules, config and metrics of one

### Networking
- `cubepathinc.cloud.network` - Manage private networks
- `cubepathinc.cloud.network_info` - List networks
- `cubepathinc.cloud.network_route` - Manage static routes on a private network
- `cubepathinc.cloud.network_bgp_peer` - Manage BGP peers (Dynamic Routes) on a private network
- `cubepathinc.cloud.floating_ip` - Manage floating IP lifecycle and assignments
- `cubepathinc.cloud.floating_ip_reverse_dns` - Manage the reverse DNS of a floating IP
- `cubepathinc.cloud.floating_ip_info` - List floating IPs
- `cubepathinc.cloud.nat_gateway` - Manage NAT gateways (create, update, resize, protect, move)
- `cubepathinc.cloud.nat_gateway_info` - List NAT gateways and available plans
- `cubepathinc.cloud.firewall_group` - Manage VPS firewall groups
- `cubepathinc.cloud.firewall_group_info` - List firewall groups

### DNS
- `cubepathinc.cloud.dns_zone` - Manage DNS zones
- `cubepathinc.cloud.dns_zone_info` - List DNS zones, GeoDNS regions, SOA and health checks
- `cubepathinc.cloud.dns_zone_soa` - Manage the SOA settings of a zone
- `cubepathinc.cloud.dns_record_health_check` - Manage health checks of DNS records
- `cubepathinc.cloud.dns_record` - Manage DNS records
- `cubepathinc.cloud.dns_record_info` - List DNS records

### Load Balancer
- `cubepathinc.cloud.loadbalancer` - Manage load balancers (create, update, resize, protect, move)
- `cubepathinc.cloud.loadbalancer_info` - List load balancers and plans
- `cubepathinc.cloud.loadbalancer_listener` - Manage listeners
- `cubepathinc.cloud.loadbalancer_target` - Manage targets, one at a time or in batches
- `cubepathinc.cloud.loadbalancer_health_check` - Configure health checks

### CDN
- `cubepathinc.cloud.cdn_zone` - Manage CDN zones
- `cubepathinc.cloud.cdn_zone_info` - List CDN zones and plans; origins, rules, WAF rules, purges, pricing and metrics of a zone
- `cubepathinc.cloud.cdn_zone_action` - Request SSL, move, purge cache, rotate the Token Auth secret, sign URLs
- `cubepathinc.cloud.cdn_origin` - Manage CDN origins, including TCP or HTTP health checks (`health_check_type`, `health_check_method`, `health_check_expected_status`, `health_check_interval`, `health_check_threshold`); the returned origin carries `health_status`, `health_detail` and `health_changed_at`
- `cubepathinc.cloud.cdn_rule` - Manage CDN edge rules
- `cubepathinc.cloud.cdn_waf_rule` - Manage CDN WAF rules

### Object Storage
- `cubepathinc.cloud.object_storage_bucket` - Manage S3 compatible buckets, their tags (`tags`, `purge_tags`) and Object Lock (`object_lock`, `object_lock_default`, `accept_object_lock_terms`; `bypass_governance` on a forced delete)
- `cubepathinc.cloud.object_storage_access_key` - Manage S3 access keys (the secret is returned only on create; permission, buckets (`buckets` or `all_buckets`) and `bypass_governance` are updated in place on an existing key)
- `cubepathinc.cloud.object_storage_info` - List tiers, buckets (filter by `tags`), keys, replications, replication grants of a bucket, bucket detail and monthly usage
- `cubepathinc.cloud.object_storage_bucket_lifecycle` - Set or remove every lifecycle rule of a bucket (objects are deleted permanently, within 48 hours of their due date)
- `cubepathinc.cloud.object_storage_replication` - Replicate a bucket to another CubePath bucket of the same tier or to an external S3 compatible bucket over HTTPS (versioning required, no Object Lock on the source; the external secret is never returned)
- `cubepathinc.cloud.object_storage_replication_grant` - Let another organization replicate into a bucket with a one use grant (the token is returned only on create)
- `cubepathinc.cloud.object_storage_event_destination` - Manage event notification destinations: signed webhooks or Slack/Discord channels (the signing secret is returned only on create or with `rotate_secret`)
- `cubepathinc.cloud.object_storage_event_rule` - Send a bucket's object events (created, removed, tagging) matching a prefix and suffix to a destination

To serve a bucket publicly, add it to a CDN zone with `cubepathinc.cloud.cdn_origin` and
`object_storage_bucket_uuid`. Buckets are never public on their own.

A replication to another CubePath bucket stays on the same cluster, so it is not a disaster
recovery copy: use an external destination for an off site copy. Replication to an external
destination is billed as egress of the source bucket.

### DDoS Mitigation
- `cubepathinc.cloud.ddos_protection_profile` - Tune the protection profile of a Premium IP (settings, countries, ASNs, prefix lists)
- `cubepathinc.cloud.ddos_firewall_rule` - Manage scrubbing firewall rules of an IP
- `cubepathinc.cloud.ddos_prefix_list` - Manage custom prefix lists and their entries
- `cubepathinc.cloud.ddos_mitigation_info` - List protected IPs, countries, ASNs, prefix lists, profiles and rules
- `cubepathinc.cloud.ddos_traffic_info` - Query captured packets and pass/drop statistics
- `cubepathinc.cloud.ddos_attack_info` - List DDoS attacks, with details and traffic graph of one

### Cloud Alerts
- `cubepathinc.cloud.cloud_alert` - Manage alerts on any resource the alert catalog lists (VPS, baremetal servers, Kubernetes clusters, load balancers, NAT gateways, CDN zones, managed databases, Object Storage...), including state signals that need no operator or threshold
- `cubepathinc.cloud.cloud_alert_channel` - Manage email, Slack, Discord, Microsoft Teams, Telegram, signed webhook and on-call (PagerDuty, Squadcast) notification channels
- `cubepathinc.cloud.cloud_alert_info` - List alerts and channels, with the history of one alert

### Video Transcoder
- `cubepathinc.cloud.transcoder_job` - Submit or cancel transcoding jobs
- `cubepathinc.cloud.transcoder_job_info` - List jobs, or read one with its outputs

### Account
- `cubepathinc.cloud.project` - Manage projects
- `cubepathinc.cloud.project_info` - List projects
- `cubepathinc.cloud.ssh_key` - Manage and rename SSH keys
- `cubepathinc.cloud.ssh_key_info` - List SSH keys

### Reference
- `cubepathinc.cloud.plan_info` - List VPS plans
- `cubepathinc.cloud.template_info` - List OS templates
- `cubepathinc.cloud.location_info` - List locations

### Inventory
- `cubepathinc.cloud.cubepath` - Dynamic inventory plugin

## Example

```yaml
- name: Deploy infrastructure
  hosts: localhost
  tasks:
    - name: Create project
      cubepathinc.cloud.project:
        api_token: "{{ cubepath_token }}"
        name: production
        state: present
      register: project

    - name: Create VPS
      cubepathinc.cloud.vps:
        api_token: "{{ cubepath_token }}"
        name: web-01
        project_id: "{{ project.project.id }}"
        plan: gp.nano
        template: debian-13
        location: eu-bcn-1
        ssh_keys:
          - deploy-key
        state: present
```

## License

GPL-3.0-or-later
