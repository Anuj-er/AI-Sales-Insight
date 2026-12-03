from ipaddress import ip_address

from fastapi import Request
from slowapi import Limiter
from slowapi.util import get_remote_address


def upload_client(request: Request) -> str:
    # Only the API-key protected upload route uses this key. The trusted web
    # proxy sets its own header using Vercel's platform-provided visitor IP.
    visitor = request.headers.get("x-sales-client-ip")
    if visitor:
        try:
            return str(ip_address(visitor))
        except ValueError:
            pass
    return get_remote_address(request)


limiter = Limiter(key_func=upload_client)
