from fastapi import Header, HTTPException, status


async def require_api_key(
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
) -> None:
    from core.config import get_settings

    if not x_api_key or x_api_key != get_settings().api_key:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing API key",
        )
