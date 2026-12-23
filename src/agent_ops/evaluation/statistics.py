"""Means with 95 % intervals."""

import math
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

RESAMPLES = 10_000
Z_95 = 1.959964


@dataclass(frozen=True)
class Estimate:
    value: float
    low: float
    high: float
    count: int
    method: str = "bootstrap"


def bootstrap(values: Sequence[float], seed: int = 0) -> Estimate:
    """Percentile bootstrap of the mean. The questions are drawn with replacement."""
    return bootstrap_groups([[value] for value in values], seed)


def bootstrap_groups(groups: Sequence[Sequence[float]], seed: int = 0) -> Estimate:
    """Mean of all values if they come in groups, such as the statements of one answer.

    Values of one group resemble each other, so whole groups are drawn; drawing single values
    would give intervals that are too narrow.
    """
    filled = [group for group in groups if group]
    values = [value for group in filled for value in group]
    if len(set(values)) == 1 and values[0] in (0, 1):
        # Resampling identical values always gives the same mean: an interval of width zero,
        # which would claim certainty after a handful of questions.
        return wilson(int(sum(values)), len(values))
    if not values:
        raise ValueError("cannot estimate a mean without values")
    sums = np.asarray([sum(group) for group in filled], dtype=np.float64)
    sizes = np.asarray([len(group) for group in filled], dtype=np.float64)
    rng = np.random.default_rng(seed)
    drawn = rng.integers(0, len(filled), (RESAMPLES, len(filled)))
    means = sums[drawn].sum(axis=1) / sizes[drawn].sum(axis=1)
    low, high = np.quantile(means, [0.025, 0.975])
    return Estimate(float(sums.sum() / sizes.sum()), float(low), float(high), len(values))


def paired_difference(new: Sequence[float], old: Sequence[float], seed: int = 0) -> Estimate:
    """Mean of new - old. Both must come from the same questions in the same order."""
    differences = [a - b for a, b in zip(new, old, strict=True)]
    if len(set(differences)) == 1:
        # See above, but there is no simple interval for a difference that never varied.
        return Estimate(differences[0], math.nan, math.nan, len(differences), "none")
    return bootstrap(differences, seed)


def wilson(successes: int, count: int) -> Estimate:
    """Wilson score interval of a proportion; it also works for 0 % and 100 %."""
    share = successes / count
    scale = 1 + Z_95**2 / count
    centre = (share + Z_95**2 / (2 * count)) / scale
    half = Z_95 / scale * math.sqrt(share * (1 - share) / count + (Z_95 / (2 * count)) ** 2)
    return Estimate(share, max(0.0, centre - half), min(1.0, centre + half), count, "wilson")
