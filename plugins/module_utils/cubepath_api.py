# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)
from __future__ import absolute_import, division, print_function
__metaclass__ = type

import json
import time

from ansible.module_utils.urls import open_url
from ansible.module_utils.basic import env_fallback
from ansible.module_utils.six.moves.urllib.error import HTTPError, URLError
from ansible.module_utils.six.moves.urllib.parse import quote, urlencode


DEFAULT_API_URL = 'https://api.cubepath.com'

# Version of the collection, the same as `version` in galaxy.yml (a unit test compares them, so a
# release bumps both). It goes into the User-Agent of every request, so the API logs can tell the
# collection versions apart.
COLLECTION_VERSION = '2.7.0'
USER_AGENT = 'CubePathAnsible/%s' % COLLECTION_VERSION
# Name and version of the client on every request (REST and GraphQL), so the platform can tell the clients
# and their versions apart: `X-CubePath-Client: <name>/<version>`.
CLIENT_NAME = 'cubepath-ansible'
CLIENT_HEADER = '%s/%s' % (CLIENT_NAME, COLLECTION_VERSION)

# The API sets this header on every answer (any status) to a token limited to projects.
LIMITED_HEADER = 'X-CubePath-Limited'

GRAPHQL_PATH = '/graphql'
# The public GraphQL schema answers with a closed set of `extensions.code` values; each one maps to the HTTP
# status the REST API gave for the same failure, so the module errors stay what they were.
GRAPHQL_STATUS = {
    'UNAUTHENTICATED': 401,
    'FORBIDDEN': 403,
    'NOT_FOUND': 404,
    'BAD_USER_INPUT': 400,
    'RATE_LIMITED': 429,
    'QUERY_TOO_COMPLEX': 400,
    'METRICS_UNAVAILABLE': 503,
    'INTERNAL_ERROR': 500,
}
# A RATE_LIMITED answer tells how long to wait (`retryAfterMs`); a short wait is retried, a long one is reported.
GRAPHQL_MAX_RETRY_WAIT = 10


def cubepath_argument_spec():
    return dict(
        api_token=dict(
            type='str',
            required=True,
            no_log=True,
            fallback=(env_fallback, ['CUBEPATH_API_TOKEN']),
        ),
        api_url=dict(type='str', default=DEFAULT_API_URL),
        api_timeout=dict(type='int', default=60),
        validate_certs=dict(type='bool', default=True),
    )


def client_headers():
    """The headers that identify the collection on every request, REST or GraphQL."""
    return {'User-Agent': USER_AGENT, 'X-CubePath-Client': CLIENT_HEADER}


def _query_value(value):
    if isinstance(value, bool):
        return 'true' if value else 'false'
    return value


def path_quote(value):
    """Quote a value for a URL path segment. A CIDR keeps its slash, which the API expects literally."""
    return quote(str(value), safe='/:')


class CubePathAPIError(Exception):
    """A failed call of CubePathAPI.try_graphql: the message the module would have failed with, and the GraphQL
    `extensions.code`, `reason` and HTTP status when there were any."""

    def __init__(self, msg, error_code=None, error_reason=None, status=None):
        super(CubePathAPIError, self).__init__(msg)
        self.msg = msg
        self.error_code = error_code
        self.error_reason = error_reason
        self.status = status


class CubePathAPI:
    def __init__(self, module):
        self.module = module
        # While True (inside try_graphql), a failure raises CubePathAPIError instead of failing the module.
        self._raise_errors = False
        self.api_token = module.params['api_token']
        self.api_url = module.params['api_url'].rstrip('/')
        self.timeout = module.params.get('api_timeout', 60)
        self.validate_certs = module.params.get('validate_certs', True)
        # True once any answer carried X-CubePath-Limited: the token is limited to projects. Stays True afterwards.
        self.limited = False
        self.headers = {
            'Authorization': 'Bearer %s' % self.api_token,
            'Content-Type': 'application/json',
            'X-Requested-With': 'XMLHttpRequest',
        }
        self.headers.update(client_headers())

    def _note_limited(self, headers):
        """Remember that the token is limited to projects when an answer carries the header."""
        try:
            if headers is not None and headers.get(LIMITED_HEADER):
                self.limited = True
        except Exception:
            pass

    def scope_hint(self, status):
        """What to add to a 403 or 404 when the token is limited to projects, '' otherwise."""
        if not self.limited:
            return ''
        if status == 404:
            return (' (this API token is limited to projects: a 404 also means the resource is outside the '
                    'projects of the token)')
        if status == 403:
            return (' (this API token is limited to projects: the routes of the organization, such as floating IPs, '
                    'alert channels or project management, are closed to it)')
        return ''

    def _request(self, method, endpoint, data=None, params=None, raw=False, busy_timeout=0):
        """Call the API and return the decoded answer.

        `busy_timeout` keeps retrying a 409 (the platform is busy with another operation of the
        resource) for up to that many seconds, for operations the API documents as retryable.
        """
        url = '%s%s' % (self.api_url, endpoint)
        if params:
            # A list value is sent as a repeated parameter (tag=a&tag=b).
            pairs = []
            for k, v in params.items():
                if isinstance(v, (list, tuple)):
                    pairs.extend((k, _query_value(item)) for item in v if item is not None)
                elif v is not None:
                    pairs.append((k, _query_value(v)))
            query = urlencode(pairs)
            if query:
                url = '%s?%s' % (url, query)

        # An empty list is a valid body (for example "detach every key"), only None means no body.
        body = json.dumps(data) if data is not None else None
        retries = 3
        attempt = 0
        deadline = time.time() + busy_timeout

        while True:
            try:
                response = open_url(
                    url,
                    method=method,
                    headers=self.headers,
                    data=body,
                    timeout=self.timeout,
                    validate_certs=self.validate_certs,
                )
                self._note_limited(getattr(response, 'headers', None))
                status_code = response.getcode()
                if status_code == 204:
                    return {}
                content = response.read()
                if raw:
                    return content.decode('utf-8') if isinstance(content, bytes) else content
                if not content:
                    return {}
                return json.loads(content)
            except HTTPError as e:
                status = e.code if hasattr(e, 'code') else 0
                self._note_limited(getattr(e, 'headers', None))
                if status in (429, 502, 503, 504) and attempt < retries - 1:
                    time.sleep(2 ** attempt)
                    attempt += 1
                    continue
                if status == 409 and time.time() < deadline:
                    time.sleep(15)
                    continue
                try:
                    error_body = json.loads(e.read())
                    msg = error_body.get('detail', str(e))
                    errors = error_body.get('errors')
                    if isinstance(errors, list) and errors and isinstance(errors[0], dict):
                        msg = errors[0].get('message', msg)
                except Exception:
                    msg = str(e)
                self._fail('API request failed: %s %s - %s%s' % (method, url, msg, self.scope_hint(status)))
            except URLError as e:
                if attempt < retries - 1:
                    time.sleep(2 ** attempt)
                    attempt += 1
                    continue
                self._fail('API connection error: %s' % str(e))
            except Exception as e:
                self._fail('Unexpected error: %s' % str(e))

    def graphql(self, query, variables=None):
        """Run one GraphQL operation on the public schema and return its `data`.

        The token is the same API token as for REST. A failure ends the module with the message the
        server gave (`extensions.code` and `reason` come along in `error_code` and `error_reason`), never
        with a partial answer and never by falling back to a REST route.
        """
        payload = {'query': query}
        if variables:
            payload['variables'] = variables
        attempt = 0
        while True:
            answer = self._request('POST', GRAPHQL_PATH, payload)
            errors = answer.get('errors') if isinstance(answer, dict) else None
            if not errors:
                data = answer.get('data') if isinstance(answer, dict) else None
                if not isinstance(data, dict):
                    self._fail('API request failed: POST %s%s - the answer has no data' % (self.api_url, GRAPHQL_PATH))
                return data
            error = errors[0] if isinstance(errors[0], dict) else {'message': str(errors[0])}
            extensions = error.get('extensions') or {}
            code = extensions.get('code')
            status = GRAPHQL_STATUS.get(code, 500)
            wait = extensions.get('retryAfterMs')
            if status == 429 and isinstance(wait, int) and wait / 1000.0 <= GRAPHQL_MAX_RETRY_WAIT and attempt < 2:
                time.sleep(max(wait / 1000.0, 0.1))
                attempt += 1
                continue
            if status == 503 and attempt < 2:
                time.sleep(2 ** attempt)
                attempt += 1
                continue
            reason = extensions.get('reason')
            message = error.get('message') or 'GraphQL error'
            if reason and reason not in message:
                message = '%s (%s)' % (message, reason)
            self._fail('API request failed: POST %s%s - %s%s' % (self.api_url, GRAPHQL_PATH, message,
                                                                 self.scope_hint(status)),
                       error_code=code, error_reason=reason, status=status)

    def try_graphql(self, query, variables=None):
        """graphql() for a read the module can do without: the same retries, but a failure raises
        CubePathAPIError instead of ending the module, so the caller decides what to keep."""
        self._raise_errors = True
        try:
            return self.graphql(query, variables)
        finally:
            self._raise_errors = False

    def _fail(self, msg, **extra):
        if self._raise_errors:
            raise CubePathAPIError(msg, **extra)
        self.module.fail_json(msg=msg, **extra)

    def get(self, endpoint, params=None):
        return self._request('GET', endpoint, params=params)

    def get_raw(self, endpoint, params=None):
        """GET an endpoint that answers plain text (for example a kubeconfig YAML)."""
        return self._request('GET', endpoint, params=params, raw=True)

    def post(self, endpoint, data=None, params=None, busy_timeout=0):
        return self._request('POST', endpoint, data, params=params, busy_timeout=busy_timeout)

    def put(self, endpoint, data=None, params=None):
        return self._request('PUT', endpoint, data, params=params)

    def patch(self, endpoint, data=None):
        return self._request('PATCH', endpoint, data)

    def delete(self, endpoint, data=None, params=None):
        return self._request('DELETE', endpoint, data, params=params)
