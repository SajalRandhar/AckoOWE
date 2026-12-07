from dataclasses import dataclass


@dataclass(frozen=True)
class Principal:
    id: str
    email: str
    display_name: str
    given_name: str = ''


def employee_from_claims(claims: dict, domains: tuple[str, ...], nonce: str) -> Principal:
    hosted_domain = claims.get('hd')
    if claims.get('nonce') != nonce or not isinstance(hosted_domain, str) or hosted_domain.lower() not in domains:
        raise ValueError('Sign in with your organization account.')
    if claims.get('email_verified') is not True or not claims.get('sub') or not claims.get('email'):
        raise ValueError('Google did not return a verified employee identity.')
    return Principal('google:' + claims['sub'], claims['email'], claims.get('name') or claims['email'], claims.get('given_name') or '')


DEMO_EMPLOYEE = Principal('demo:employee', '', 'Demo workspace')
