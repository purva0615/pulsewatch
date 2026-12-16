"""Bounded HTTP/1.1 GET; validate all DNS answers, connect to numeric IP, verify TLS hostname.
No redirects, proxies, cookies, custom headers, credentials or response persistence.
"""
import asyncio, ssl, socket, time, re
from dataclasses import dataclass
from urllib.parse import urlsplit
from .security import target_host, public_addresses

@dataclass(frozen=True)
class Observation:
    outcome: str
    reason: str
    latency_ms: float|None=None
    http_status: int|None=None

async def resolve(host,port):
    ans=await asyncio.get_running_loop().getaddrinfo(host,port,type=socket.SOCK_STREAM,proto=socket.IPPROTO_TCP)
    return public_addresses(x[4][0] for x in ans)

async def body(reader,headers):
    limit=65536
    te=headers.get('transfer-encoding','').lower()
    if te:
        if te!='chunked' or 'content-length' in headers: raise ValueError('invalid transfer encoding')
        data=bytearray()
        while len(data)<limit:
            line=await reader.readuntil(b'\r\n')
            if len(line)>100: raise ValueError('invalid chunk')
            raw=line.split(b';',1)[0].strip()
            if not re.fullmatch(b'[0-9a-fA-F]{1,16}',raw): raise ValueError('invalid chunk')
            n=int(raw,16)
            if n==0: break
            read=min(n,limit-len(data)); data.extend(await reader.readexactly(read))
            if read<n or len(data)==limit: break
            if await reader.readexactly(2)!=b'\r\n': raise ValueError('invalid chunk ending')
        return bytes(data)
    if 'content-length' in headers:
        raw=headers['content-length']
        if not re.fullmatch(r'[0-9]{1,20}',raw): raise ValueError('invalid length')
        return await reader.readexactly(min(int(raw),limit))
    data=bytearray()
    while len(data)<limit:
        chunk=await reader.read(min(8192,limit-len(data)))
        if not chunk: break
        data.extend(chunk)
    return bytes(data)

async def exchange(url,host,ip,expected,contains):
    p=urlsplit(url); tls=p.scheme=='https'; port=443 if tls else 80
    context=ssl.create_default_context() if tls else None
    reader,writer=await asyncio.open_connection(ip,port,ssl=context,server_hostname=host if tls else None,limit=16384)
    try:
        path=p.path or '/'
        if p.query: path+='?'+p.query
        writer.write(f'GET {path} HTTP/1.1\r\nHost: {host}\r\nUser-Agent: PulseWatch/1\r\nAccept: */*\r\nAccept-Encoding: identity\r\nConnection: close\r\n\r\n'.encode('ascii'))
        await writer.drain()
        raw=await reader.readuntil(b'\r\n\r\n')
        if len(raw)>16384: raise ValueError('large headers')
        lines=raw.decode('iso-8859-1').split('\r\n'); parts=lines[0].split(' ',2)
        if len(parts)<2 or parts[0] not in ('HTTP/1.0','HTTP/1.1') or not re.fullmatch(r'[1-5][0-9]{2}',parts[1]): raise ValueError('invalid HTTP status')
        status=int(parts[1]); headers={}
        for line in lines[1:]:
            if not line: continue
            key,sep,value=line.partition(':'); key=key.lower()
            if not sep or not re.fullmatch(r'[!#$%&\'*+.^_`|~0-9a-z-]+',key): raise ValueError('invalid header')
            if key in headers and key in ('content-length','transfer-encoding','content-encoding'): raise ValueError('ambiguous header')
            headers[key]=value.strip()
        if 300<=status<400: return 'failure','redirect_blocked',status
        if status!=expected: return 'failure','unexpected_status',status
        if contains:
            if headers.get('content-encoding','identity').lower()!='identity': return 'failure','unsupported_content_encoding',status
            if contains.encode('utf-8') not in await body(reader,headers): return 'failure','body_mismatch_or_limit',status
        return 'success','ok',status
    finally:
        writer.close() # avoid unbounded TLS shutdown

async def probe(m,cfg):
    start=time.monotonic()
    def elapsed(): return round((time.monotonic()-start)*1000,2)
    try:
        host=target_host(m['url'],cfg.allowed_hosts,allow_http=cfg.allow_http)
    except ValueError: return Observation('unknown','target_policy_rejected')
    try:
        async with asyncio.timeout(m['timeout']):
            try: ips=await resolve(host,443 if m['url'].startswith('https:') else 80)
            except ValueError: return Observation('unknown','unsafe_dns')
            except socket.gaierror: return Observation('failure','dns_error',elapsed())
            # Resolve each attempt and pin to one verified numeric address. No hostname re-resolution.
            outcome,reason,status=await exchange(m['url'],host,ips[0],m['expected_status'],m['contains'])
            return Observation(outcome,reason,elapsed(),status)
    except TimeoutError: return Observation('failure','timeout',elapsed())
    except ssl.SSLError: return Observation('failure','tls_error',elapsed())
    except (OSError,asyncio.IncompleteReadError): return Observation('failure','network_error',elapsed())
    except (ValueError,asyncio.LimitOverrunError): return Observation('failure','invalid_response',elapsed())

async def run_probe(m,cfg,call=probe):
    attempts=[]
    for i in range(m['retries']+1):
        result=await call(m,cfg); attempts.append(result)
        retryable=result.reason in ('timeout','network_error','dns_error') or (result.reason=='unexpected_status' and result.http_status in (408,429,500,502,503,504))
        if not retryable or i==m['retries']: break
        await asyncio.sleep(.25*(2**i))
    return attempts
