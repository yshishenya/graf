from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import FileResponse

from twobrain_rec_server.cabinet.templates import (
    cabinet_static_dir,
)

router = APIRouter(tags=["cabinet-web"])


@router.api_route("/favicon.ico", methods=["GET", "HEAD"], include_in_schema=False)
async def browser_favicon() -> FileResponse:
    return FileResponse(
        f"{cabinet_static_dir()}/favicon.ico",
        media_type="image/x-icon",
    )


@router.api_route("/favicon.svg", methods=["GET", "HEAD"], include_in_schema=False)
async def browser_favicon_svg() -> FileResponse:
    return FileResponse(
        f"{cabinet_static_dir()}/favicon.svg",
        media_type="image/svg+xml",
    )


@router.api_route("/apple-touch-icon.png", methods=["GET", "HEAD"], include_in_schema=False)
@router.api_route(
    "/apple-touch-icon-precomposed.png", methods=["GET", "HEAD"], include_in_schema=False
)
async def browser_apple_touch_icon() -> FileResponse:
    return FileResponse(
        f"{cabinet_static_dir()}/apple-touch-icon.png",
        media_type="image/png",
    )
