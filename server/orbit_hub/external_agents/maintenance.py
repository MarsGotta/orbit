"""Reflect local administrator changes in connected Macs and retire old work."""

import asyncio

# Bound the Mac's roster refresh and the visible interrupt timeout to one
# second past a database change. HTTP checks authorization in its own requests.
REFRESH_SECONDS = 1
# Deleting closed receipts once a minute keeps retention cleanup off the
# request path. Cursor validity has its own check during every read.
CLEANUP_SECONDS = 60


async def maintain(hub):
    repo = hub.store.external_agents
    last = repo.roster()
    loop = asyncio.get_running_loop()
    cleanup = loop.time()
    while True:
        now_ms = round(hub.now() * 1000)
        roster = repo.roster()
        if roster:
            retired = await loop.run_in_executor(hub.store_executor, repo.expire_stops, now_ms)
            if roster != last:
                hub.agents.sync_external()
                hub.agents.changed()
                repo.notify()
            if roster != last or retired:
                for runtime in list(hub.runtimes.values()):
                    if not runtime.revoked:
                        active = repo.active_turns(runtime.device)
                        sessions_with_cards = {owner for owner, _, _ in runtime.pending.values()}
                        for session in sessions_with_cards - active.keys():
                            if runtime.external_session(session):
                                runtime.controls.retire_external(session, "turn_retired")
                        await runtime.changed()
            if loop.time() >= cleanup:
                await loop.run_in_executor(hub.store_executor, repo.mailbox.expire, now_ms)
                cleanup = loop.time() + CLEANUP_SECONDS
        last = roster
        await asyncio.sleep(REFRESH_SECONDS)
