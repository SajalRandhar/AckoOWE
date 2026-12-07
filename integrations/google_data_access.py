"""Read-only access checks for configured Google Workspace files."""

from dataclasses import dataclass
from urllib.parse import quote

from integrations.bigquery_access import BIGQUERY_SCOPE

GOOGLE_DATA_SCOPES = {
    'bigquery': BIGQUERY_SCOPE,
    'drive': 'https://www.googleapis.com/auth/drive.metadata.readonly',
    'sheets': 'https://www.googleapis.com/auth/spreadsheets.readonly',
}


@dataclass(frozen=True)
class GoogleFileAccess:
    source: str
    file_id: str

    @property
    def binding(self) -> str:
        return f'{self.source}|{self.file_id}'

    def check(self, token: str) -> str:
        from requests import RequestException, get

        file_id = quote(self.file_id, safe='')
        if self.source == 'drive':
            endpoint = f'https://www.googleapis.com/drive/v3/files/{file_id}'
            params = {'fields': 'id,trashed', 'supportsAllDrives': 'true'}
            identifier = 'id'
        else:
            endpoint = f'https://sheets.googleapis.com/v4/spreadsheets/{file_id}'
            params = {'fields': 'spreadsheetId'}
            identifier = 'spreadsheetId'
        try:
            with get(endpoint, params=params, headers={'Authorization': f'Bearer {token}'},
                     allow_redirects=False, timeout=8) as response:
                if response.status_code in (401, 403, 404):
                    return 'denied'
                if response.status_code != 200:
                    return 'unavailable'
                result = response.json()
                return 'verified' if result.get(identifier) == self.file_id and not result.get('trashed') else 'unavailable'
        except (RequestException, ValueError, AttributeError):
            return 'unavailable'
