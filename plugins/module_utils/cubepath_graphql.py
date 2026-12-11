# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)
from __future__ import absolute_import, division, print_function
__metaclass__ = type

# Helpers shared by the modules that read the public GraphQL schema instead of the REST routes. They keep the
# module output as it was: GraphQL gives Unix seconds and camelCase names where the REST routes gave text
# timestamps and snake_case names.

import re
import time
from datetime import datetime, timedelta

_ISO = re.compile(
    r'^(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}):(\d{2})(?::(\d{2})(?:\.(\d{1,6})\d*)?)?)?'
    r'(Z|z|[+-]\d{2}(?::?\d{2})?)?$'
)
_EPOCH = datetime(1970, 1, 1)


def snake(name):
    """camelCase to snake_case: classARequests -> class_a_requests, error4xxRate -> error_4xx_rate."""
    name = re.sub(r'(.)([A-Z][a-z]+)', r'\1_\2', name)
    name = re.sub(r'([a-z])(\d)', r'\1_\2', name)
    return re.sub(r'([a-z0-9])([A-Z])', r'\1_\2', name).lower()


def snake_keys(value):
    """The same structure with every dict key in snake_case."""
    if isinstance(value, dict):
        return dict((snake(k), snake_keys(v)) for k, v in value.items())
    if isinstance(value, list):
        return [snake_keys(v) for v in value]
    return value


def parse_datetime(value):
    """An ISO 8601 date and time as the REST routes read it: returns (text, Unix microseconds as an int).

    `text` is what the REST answer echoed back (`datetime.isoformat()`: `Z` becomes `+00:00`, a value without
    a zone stays without one). A value without a zone is UTC. A bare number is Unix seconds.
    Returns None when the value is not a date.
    """
    if isinstance(value, (int, float)) or (isinstance(value, str) and re.match(r'^\d{9,}(\.\d+)?$', value)):
        micros = int(round(float(value) * 1000000))
        moment = _EPOCH + timedelta(microseconds=micros)
        return moment.isoformat() + '+00:00', micros
    match = _ISO.match(str(value).strip())
    if not match:
        return None
    year, month, day, hour, minute, second, micro, zone = match.groups()
    moment = datetime(int(year), int(month), int(day), int(hour or 0), int(minute or 0), int(second or 0),
                      int((micro or '0').ljust(6, '0')))
    offset = timedelta(0)
    text = moment.isoformat()
    if zone:
        if zone in ('Z', 'z'):
            text += '+00:00'
        else:
            digits = zone[1:].replace(':', '')
            offset = timedelta(hours=int(digits[:2]), minutes=int(digits[2:4] or 0))
            if zone[0] == '-':
                offset = -offset
            text += '%s%s:%s' % (zone[0], digits[:2], digits[2:4] or '00')
    utc = moment - offset
    delta = utc - _EPOCH
    return text, (delta.days * 86400 + delta.seconds) * 1000000 + delta.microseconds


def rfc3339(stamp):
    """Unix seconds to `2026-12-01T09:59:30Z`, the form of the REST window fields."""
    return time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(int(stamp)))


def sql_time(stamp):
    """Unix seconds to `2026-12-01 09:50:00`, the form of the REST series buckets."""
    return time.strftime('%Y-%m-%d %H:%M:%S', time.gmtime(int(stamp)))


def iso_utc(stamp, micro=0):
    """Unix seconds (and microseconds) to `2026-12-01T09:00:00+00:00`."""
    moment = datetime(1970, 1, 1) + timedelta(seconds=int(stamp), microseconds=micro)
    return moment.isoformat() + '+00:00'


def now_seconds():
    return time.time()

