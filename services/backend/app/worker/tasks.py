from typing import Any


async def ping(_ctx: dict[str, Any]) -> str:
    """Minimal smoke task verifying ARQ worker execution."""
    return "pong"
