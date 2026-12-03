from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse

from services.analytics import MAX_FILE_SIZE_BYTES


class UploadBodyLimit:
    """Bound multipart input before FastAPI parses or spools the file."""

    def __init__(self, app):
        self.app = app
        self.limit = MAX_FILE_SIZE_BYTES + 64 * 1024  # multipart envelope

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["path"].rstrip("/") != "/api/upload" or scope["method"] != "POST":
            return await self.app(scope, receive, send)

        detail = "Upload request is too large. The file limit is 10 MiB."
        length = dict(scope["headers"]).get(b"content-length", b"")
        if length.isdigit() and (len(length) > 20 or int(length) > self.limit):
            return await JSONResponse({"detail": detail}, status_code=413)(scope, receive, send)

        total = 0

        async def bounded_receive():
            nonlocal total
            message = await receive()
            total += len(message.get("body", b""))
            if total > self.limit:
                raise HTTPException(status_code=413, detail=detail)
            return message

        await self.app(scope, bounded_receive, send)
