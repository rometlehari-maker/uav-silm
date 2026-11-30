"""Which animals fit a measured size.

Seen from straight above, an animal's body length (nose to tail, without the
tail of a fox) is the most reliable thing a thermal or normal camera gives: the
surface temperature of fur says little about the species (thick fur reads
cool, wind and wetness shift it by degrees), the size does not change.

The ranges are adult body lengths from above, widened a little for the
measurement error; young animals are smaller, so a size that fits a smaller
species is never proof on its own. Shape (round vs. long with a neck), group
(wild boar move in family groups) and place still decide the close pairs:
red deer vs. a large wild boar, roe deer vs. a young boar.
"""

from __future__ import annotations

# (min, max) body length in metres, as seen from above
LENGTH_M = {
    "moose": (2.2, 3.3),
    "red_deer": (1.6, 2.6),
    "fallow_deer": (1.3, 1.9),
    "wild_boar": (1.0, 1.9),
    "roe_deer": (0.9, 1.4),
    "wolf": (1.0, 1.6),
    "lynx": (0.8, 1.3),
    "fox": (0.5, 0.95),
    "badger": (0.6, 0.95),
    "hare": (0.4, 0.75),
}
# what the recognition model calls these
GROUPS = {"livestock": ("moose", "red_deer", "fallow_deer", "wild_boar", "roe_deer")}


def fits(length_m: float, tolerance: float = 0.15) -> list[str]:
    """Animals whose length range contains length_m (+-tolerance as a fraction,
    the measurement error), closest to the middle of their range first."""
    out = []
    for name, (lo, hi) in LENGTH_M.items():
        if lo * (1 - tolerance) <= length_m <= hi * (1 + tolerance):
            mid = 0.5 * (lo + hi)
            out.append((abs(length_m - mid) / (hi - lo), name))
    return [n for _, n in sorted(out)]


def size_class(length_m: float) -> str:
    """Plain words for the report when the species is unsure."""
    if length_m >= 2.2:
        return "moose-sized"
    if length_m >= 1.5:
        return "deer-sized (large)"
    if length_m >= 0.9:
        return "roe deer / wild boar-sized"
    if length_m >= 0.4:
        return "fox / hare-sized"
    return "smaller than a hare"
