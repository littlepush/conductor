"""Resource ownership lookup shared by turn and history routes."""

from podium.store import Store


async def owned_turn(store: Store, session_id: str, turn_id: str) -> dict | None:
    """Return a turn only when it belongs to the requested session.

    Example: row = await owned_turn(store, session_id, turn_id)
    """
    row = await store.get_turn(turn_id)
    if row is None or row["session_id"] != session_id:
        return None
    return row
