"""Check query access to one configured view without running a data query."""

import json
import os
import stat
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import HTTPSHandler, Request, build_opener

from integrations.bifrost import NoRedirect
from integrations.https import verified_tls_context

BIGQUERY_SCOPE = 'https://www.googleapis.com/auth/bigquery.readonly'


class BigQueryAccess:
    def __init__(self, project: str, view: str, location: str, service_account: str = '',
                 service_account_file: Path | None = None):
        self.project = project
        self.view = view
        self.location = location
        self.service_account = service_account
        self.service_account_file = service_account_file

    @property
    def binding(self) -> str:
        binding = '|'.join((self.project, self.view, self.location, self.service_account))
        return binding + '|local-key' if self.service_account_file else binding

    def local_key_credential(self):
        from google.oauth2.service_account import Credentials

        try:
            with self.service_account_file.open() as key_file:
                info = os.fstat(key_file.fileno())
                if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
                    raise ValueError
                key = json.load(key_file)
            if (key.get('type') != 'service_account' or key.get('client_email') != self.service_account
                    or key.get('token_uri') != 'https://oauth2.googleapis.com/token'):
                raise ValueError
            return Credentials.from_service_account_info(key, scopes=[BIGQUERY_SCOPE])
        except (OSError, AttributeError, TypeError, ValueError):
            raise ValueError('BigQuery requires a private Google key file for the configured service account.') from None

    def managed_token(self) -> str:
        import google.auth
        from google.auth import impersonated_credentials
        from google.auth.transport.requests import Request as GoogleRequest

        request = GoogleRequest()
        if self.service_account_file:
            credential = self.local_key_credential()
        else:
            credential, _ = google.auth.default(scopes=['https://www.googleapis.com/auth/cloud-platform'])
            if getattr(credential, 'service_account_email', None) == 'default':
                credential.refresh(request)
            if getattr(credential, 'service_account_email', None) != self.service_account:
                credential = impersonated_credentials.Credentials(
                    source_credentials=credential, target_principal=self.service_account,
                    target_scopes=[BIGQUERY_SCOPE], lifetime=600,
                )
        if not credential.valid:
            credential.refresh(request)
        if not credential.token:
            raise ValueError('BigQuery service credential is unavailable.')
        return credential.token

    def check(self, token: str) -> str:
        if self.service_account:
            token = self.managed_token()
        endpoint = f'https://bigquery.googleapis.com/bigquery/v2/projects/{self.project}/queries'
        body = {'query': f'SELECT 1 FROM `{self.view}` LIMIT 0', 'useLegacySql': False, 'dryRun': True}
        if self.location:
            body['location'] = self.location
        request = Request(endpoint, data=json.dumps(body).encode(),
                          headers={'Authorization': f'Bearer {token}', 'Content-Type': 'application/json'})
        try:
            with build_opener(NoRedirect(), HTTPSHandler(context=verified_tls_context())).open(request, timeout=8) as response:
                result = json.loads(response.read(64 * 1024))
            return 'unavailable' if not isinstance(result, dict) or result.get('errors') else 'verified'
        except HTTPError as exc:
            return 'denied' if exc.code in (401, 403) else 'unavailable'
        except (OSError, ValueError):
            return 'unavailable'

    # This adapter implements the documented support taxonomy contract. Other
    # views need an explicit mapping before they can be queried by Trace.
    SUPPORT_VIEW = 'storm-wall-185017.cs_gold.datamart_tickets_summary_wisdom_poc_v2'

    def trace_support(self, scope, keywords):
        from datetime import date, timedelta

        if self.view != self.SUPPORT_VIEW or not self.service_account:
            return {'status': 'unavailable', 'detail': 'Trace needs a configured support view and query identity.'}
        try:
            start, end = date.fromisoformat(scope.start), date.fromisoformat(scope.end)
            if not 0 <= (end - start).days <= 30:
                raise ValueError
        except ValueError:
            return {'status': 'unavailable', 'detail': 'Choose a reporting period of up to 31 days.'}
        if scope.intent or scope.cluster_path or not keywords or scope.lob in {'All', 'Unknown'}:
            return {'status': 'unavailable', 'detail': 'The support view has no approved mapping for this custom problem or subgroup.'}

        def parameter(name, value):
            return {'name': name, 'parameterType': {'type': 'STRING'}, 'parameterValue': {'value': value}}

        query = f"""
            SELECT COUNT(DISTINCT TO_JSON_STRING(STRUCT(fd_source, ticket_id))) AS matching_tickets
            FROM `{self.view}`
            WHERE created_at >= TIMESTAMP(DATE(@start), 'Asia/Kolkata')
              AND created_at < TIMESTAMP(DATE(@end), 'Asia/Kolkata')
              AND LOWER(TRIM(lob)) = LOWER(@lob)
              AND mail_exclusion_flag = 'Included' AND parent_ticket_id IS NULL
              AND NOT EXISTS (
                SELECT 1 FROM UNNEST(SPLIT(@keywords, ' ')) AS term
                WHERE NOT EXISTS (
                  SELECT 1 FROM UNNEST(REGEXP_EXTRACT_ALL(
                    LOWER(CONCAT(IFNULL(journey, ''), ' ', IFNULL(fd_type, ''), ' ',
                                 IFNULL(fd_sub_type1, ''), ' ', IFNULL(fd_sub_type2, ''))),
                    r'[a-z]+')) AS word
                  WHERE word = term OR word = CONCAT(term, 's')
                )
              )
        """
        body = {'query': query, 'useLegacySql': False, 'parameterMode': 'NAMED',
                'queryParameters': [parameter('start', start.isoformat()), parameter('end', (end + timedelta(days=1)).isoformat()),
                                    parameter('lob', scope.lob), parameter('keywords', ' '.join(keywords))],
                'maximumBytesBilled': '1073741824', 'timeoutMs': 8000, 'maxResults': 1}
        if self.location:
            body['location'] = self.location
        try:
            endpoint = f'https://bigquery.googleapis.com/bigquery/v2/projects/{self.project}/queries'
            request = Request(endpoint, data=json.dumps(body).encode(), headers={
                'Authorization': f'Bearer {self.managed_token()}', 'Content-Type': 'application/json'})
            with build_opener(NoRedirect(), HTTPSHandler(context=verified_tls_context())).open(request, timeout=12) as response:
                payload = json.loads(response.read(64 * 1024))
            if not payload.get('jobComplete') or payload.get('errors'):
                raise ValueError
            return {'status': 'observed', 'source': self.view, 'job_id': payload['jobReference']['jobId'],
                    'matching_tickets': int(payload['rows'][0]['f'][0]['v']), 'keywords': list(keywords),
                    'start': scope.start, 'end': scope.end,
                    'detail': 'Support tickets with matching taxonomy terms. This cannot locate the failing backend transition.'}
        except Exception:
            return {'status': 'unavailable', 'detail': 'The bounded support query did not return a completed result. Check view access and query limits.'}
