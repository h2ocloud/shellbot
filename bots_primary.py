"""Which bots are primary: up to two, in order (the first and the second).

A bot's stored `bot.primary` is `False` (not primary), `True` or `1` (first) or `2` (second).
`True` stays the first so a config written before there were two loads unchanged, and an older
build reading a newer config still sees a primary bot. Only the order of the bots that carry a flag
counts: a lone `2` is the first primary. Pure functions on a roster dict; the callers (bots.py,
api_bots_primary.py) hold the config lock and save.
"""

PRIMARY_MAX = 2


def rank_of(value) -> int:
    """0 (not primary), 1 (first) or 2 (second) from a stored `primary` value."""
    if isinstance(value, bool):
        return 1 if value else 0
    if isinstance(value, (int, float)):
        n = int(value)
        return 2 if n >= 2 else (1 if n == 1 else 0)
    return 1 if value else 0


def encode(rank: int):
    """What is stored for a rank: False, True (first) or 2 (second)."""
    return {1: True, 2: 2}.get(rank, False)


def _is_bot(entry) -> bool:
    return isinstance(entry, dict) and isinstance(entry.get("bot"), dict)


def roles(roster) -> list:
    """The primary bots, first then second (0 to 2 roles). Ties (two flags of the same rank, a
    hand-edited file) go by the roster's order."""
    ranked = []
    for i, (role, e) in enumerate((roster or {}).items()):
        r = rank_of(e["bot"].get("primary")) if _is_bot(e) else 0
        if r:
            ranked.append((r, i, role))
    ranked.sort()
    return [role for _r, _i, role in ranked[:PRIMARY_MAX]]


def first(roster) -> str:
    """The first primary bot ('' when there is none)."""
    return (roles(roster) or [""])[0]


def write(roster, order) -> None:
    """Make `order` (up to two roles) the primary bots, in that order; every other bot loses the flag."""
    order = list(order)[:PRIMARY_MAX]
    for role, e in (roster or {}).items():
        if _is_bot(e):
            e["bot"]["primary"] = encode(order.index(role) + 1 if role in order else 0)


def place(roster, role: str, slot: int = 0):
    """Put `role` on a card. slot 0: the next free slot, or nothing changes when it already is primary;
    slot 1 or 2: that slot (a bot in the other slot swaps places with it, the one that was there leaves).
    Returns "full" when slot 0 finds both taken, "not_bot" for a role that is not a bot, else ""."""
    if not _is_bot((roster or {}).get(role)):
        return "not_bot"
    current = roles(roster)
    if slot not in (1, 2):
        if role in current:
            return ""
        if len(current) >= PRIMARY_MAX:
            return "full"
        write(roster, current + [role])
        return ""
    slots = [current[i] if i < len(current) else None for i in range(PRIMARY_MAX)]
    if role in slots:
        a, b = slots.index(role), slot - 1
        slots[a], slots[b] = slots[b], slots[a]
    else:
        slots[slot - 1] = role
    write(roster, [r for r in slots if r])
    return ""


def remove(roster, role: str = "", slot: int = 0) -> None:
    """Take a bot off its card: `role`, or whoever holds `slot`, or everyone (neither given).
    The second primary becomes the first when the first leaves."""
    current = roles(roster)
    if role:
        keep = [r for r in current if r != role]
    elif slot in (1, 2):
        keep = [r for i, r in enumerate(current) if i != slot - 1]
    else:
        keep = []
    write(roster, keep)


def after_save(roster, name: str, wanted: bool, before: list) -> str:
    """The bot editor saved `name` with its primary switch `wanted`; `before` is roles() from before the save.
    On: it keeps its slot, else takes the next free one ("full" when both are taken, nothing is changed then).
    Off: it leaves and the second becomes the first."""
    if wanted:
        if name in before:
            keep = list(before)
        elif len(before) >= PRIMARY_MAX:
            return "full"
        else:
            keep = before + [name]
    else:
        keep = [r for r in before if r != name]
    write(roster, keep)
    return ""
