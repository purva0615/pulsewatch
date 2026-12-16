"""Key primitives and deny-by-default target validation. Network enforcement is in probe.py."""
import hashlib
import hmac
import ipaddress
import re
import secrets
from urllib.parse import urlsplit
from collections.abc import Iterable

LABEL = re.compile(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\Z')
KEY = re.compile(r'pw_[A-Za-z0-9_-]{43}\Z')

def issue_key() -> str:
    return 'pw_' + secrets.token_urlsafe(32)

def key_digest(key: str, pepper: bytes) -> str:
    if len(pepper) < 32 or not KEY.fullmatch(key):
        raise ValueError('invalid key or pepper')
    return hmac.new(pepper, key.encode('ascii'), hashlib.sha256).hexdigest()

def verify_key(key: str, pepper: bytes, expected: str) -> bool:
    try:
        return hmac.compare_digest(key_digest(key, pepper), expected)
    except (ValueError, TypeError):
        return False

def target_host(url: str, allowed_hosts: Iterable[str], *, allow_http: bool = False) -> str:
    """HTTPS only, exact operator-approved DNS hosts, no credentials/fragment.

    This is only the URL gate; probe.py additionally validates DNS and pins the connection.
    """
    if not url or len(url) > 2048 or not url.isascii() or any(ord(c) <= 32 or ord(c) == 127 for c in url) or '\\' in url or '#' in url or '?' in url:
        raise ValueError('invalid URL')
    try:
        p = urlsplit(url)
        if p.path.startswith('//'): raise ValueError('ambiguous path')
        host = p.hostname or ''
        port = 443 if p.scheme == 'https' else 80
        if p.scheme not in (('https','http') if allow_http else ('https',)) or p.username is not None or p.password is not None or p.port not in (None, port):
            raise ValueError('HTTPS port 443 only, without credentials')
        if not host or len(host) > 253 or '.' not in host or any(not LABEL.fullmatch(x) for x in host.split('.')):
            raise ValueError('invalid hostname')
        if p.netloc.lower() not in (host, host + ':' + str(port)):
            raise ValueError('ambiguous authority')
        try:
            ipaddress.ip_address(host)
        except ValueError:
            pass
        else:
            raise ValueError('IP literal forbidden')
        if host not in {x.lower() for x in allowed_hosts}:
            raise ValueError('host not approved')
        return host
    except (UnicodeError, ValueError) as exc:
        raise ValueError('target rejected') from exc

def public_addresses(addresses: Iterable[str]) -> tuple[str, ...]:
    ips = []
    for value in addresses:
        if '%' in value:
            raise ValueError('scoped address forbidden')
        ip = ipaddress.ip_address(value)
        # Reject IPv6 transition/translation ranges rather than rely on IPv4 mapping.
        if ip.version == 6 and (ip.ipv4_mapped or ip.sixtofour or ip.teredo or ip in ipaddress.ip_network('64:ff9b::/96') or ip in ipaddress.ip_network('64:ff9b:1::/48')):
            raise ValueError('IPv6 transition address forbidden')
        if not ip.is_global or ip.is_multicast or ip.is_reserved or ip.is_loopback or ip.is_link_local or ip.is_unspecified:
            raise ValueError('non-public address')
        ips.append(str(ip))
    if not ips:
        raise ValueError('no DNS addresses')
    return tuple(dict.fromkeys(ips))
