"""State-schema migrations. Each migration upgrades a checkpoint's JSON state by
one schema version. The registry chains them so an old checkpoint (v1) can be
migrated forward to the current version deterministically.
"""

from __future__ import annotations

from collections.abc import Callable

from agent_os.state.schema import STATE_SCHEMA_VERSION

# A migration maps a state dict at version N to a state dict at version N+1.
Migration = Callable[[dict], dict]

_MIGRATIONS: dict[int, Migration] = {}


def register_migration(from_version: int) -> Callable[[Migration], Migration]:
    def deco(fn: Migration) -> Migration:
        _MIGRATIONS[from_version] = fn
        return fn

    return deco


@register_migration(1)
def _v1_to_v2(state: dict) -> dict:
    """v1 stored a flat ``reasons`` list; v2 introduces the ``uncertainties`` field
    and renames ``notes`` → ``assumptions`` inside the operational record."""
    state = dict(state)
    record = dict(state.get("record", {}))
    if "uncertainties" not in record:
        record["uncertainties"] = []
    if "assumptions" not in record and "notes" in record:
        record["assumptions"] = record.pop("notes")
    record.setdefault("assumptions", [])
    state["record"] = record
    state["schema_version"] = 2
    return state


def migrate_state(state: dict, target_version: int = STATE_SCHEMA_VERSION) -> dict:
    """Migrate a state dict forward to ``target_version``. Idempotent when already
    at or above the target."""
    current = int(state.get("schema_version", 1))
    while current < target_version:
        migration = _MIGRATIONS.get(current)
        if migration is None:
            raise ValueError(f"No migration registered from schema version {current}")
        state = migration(state)
        new_version = int(state.get("schema_version", current + 1))
        if new_version <= current:  # guard against non-advancing migrations
            raise ValueError(f"Migration from {current} did not advance schema_version")
        current = new_version
    return state


def needs_migration(state: dict, target_version: int = STATE_SCHEMA_VERSION) -> bool:
    return int(state.get("schema_version", 1)) < target_version
