"""Detached broker process for the Pulse shared shell space."""

from __future__ import annotations

import asyncio
import sys

from .space import SpaceBroker


async def _serve(socket_path: str, cwd: str, shell: str | None) -> None:
    broker = SpaceBroker(socket_path, cwd, shell)
    await broker.serve()


def main(argv: list[str] | None = None) -> None:
    args = sys.argv[1:] if argv is None else argv
    if len(args) not in (2, 3):
        raise SystemExit("usage: python -m pulse.broker SOCKET CWD [SHELL]")
    try:
        asyncio.run(_serve(args[0], args[1], args[2] if len(args) == 3 else None))
    except (KeyboardInterrupt, RuntimeError):
        pass


if __name__ == "__main__":
    main()
