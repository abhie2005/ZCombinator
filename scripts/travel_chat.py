"""Terminal chat with the Continuum travel agent (stand-in for iMessage until the Photon connector lands).

    uv run python scripts/travel_chat.py                 # memory in .data/travel
    uv run python scripts/travel_chat.py --fresh         # start with empty memory

Type as yourself. Commands:
    /f <text>      reply as your friend (CONTINUUM_FRIEND_NAME); exactly what an iMessage from them would do
    /memory        show what the agent remembers (preferences, facts, permissions) and its learned playbooks
    /quit
"""

from __future__ import annotations

import argparse
import asyncio
import os
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def _args() -> argparse.Namespace:
    p = argparse.ArgumentParser()
    p.add_argument("--data", default=".data/travel")
    p.add_argument("--fresh", action="store_true")
    p.add_argument("--quiet", action="store_true", help="hide agent progress lines")
    return p.parse_args()


async def main() -> None:
    args = _args()
    if args.fresh and Path(args.data).exists():
        shutil.rmtree(args.data)
    os.environ["CONTINUUM_DATA_DIR"] = args.data
    from continuum import telemetry
    from continuum.travel.brain import Brain

    telemetry.init()

    async def to_owner(_thread: str, text: str) -> None:
        print(f"\n\033[1;36mContinuum ▸\033[0m {text}\n", flush=True)

    async def to_contact(_handle: str, name: str, text: str) -> None:
        print(f"\n\033[1;35m[iMessage → {name}] ▸\033[0m {text}\n", flush=True)

    brain = Brain(to_owner, to_contact, verbose=not args.quiet)
    friend = (brain.contacts() or [None])[0]
    print(__doc__)
    loop = asyncio.get_running_loop()
    while True:
        line = (await loop.run_in_executor(None, input, "you ▸ ")).strip()
        if not line:
            continue
        if line == "/quit":
            break
        if line == "/memory":
            print("\n".join(brain.memory_lines()) or "(empty)")
            for pb in brain.playbook_toc():
                print(f"\nplaybook {pb['request_type']}:\n  " + "\n  ".join(pb["lines"]))
            continue
        if line.startswith("/f "):
            if friend is None:
                print("No friend configured (CONTINUUM_FRIEND_NAME / CONTINUUM_FRIEND_HANDLE).")
                continue
            print(f"\033[1;35m[{friend['name']} ▸]\033[0m {line[3:]}")
            await brain.on_contact_message(friend["handle"], line[3:])
            continue
        await brain.on_owner_message("owner", line)
    await brain.wait_idle()
    telemetry.flush()


if __name__ == "__main__":
    asyncio.run(main())
