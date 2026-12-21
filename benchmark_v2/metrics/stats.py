"""Bootstrap confidence intervals and paired significance tests across systems."""

from __future__ import annotations

import random
import statistics
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class BootstrapCI:
    n: int
    mean: float
    ci_low: float
    ci_high: float
    alpha: float = 0.05

    def to_dict(self) -> dict[str, float | int]:
        return asdict(self)


@dataclass(frozen=True)
class PairedSignificance:
    metric: str
    system_a: str
    system_b: str
    n: int
    mean_a: float
    mean_b: float
    delta: float
    ci_low: float
    ci_high: float
    p_value: float
    alpha: float
    significant: bool

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


def bootstrap_ci(
    values: Sequence[float],
    *,
    n_resamples: int = 2000,
    alpha: float = 0.05,
    seed: int = 42,
) -> BootstrapCI:
    """Compute percentile bootstrap CI for the sample mean."""
    if not values:
        return BootstrapCI(n=0, mean=0.0, ci_low=0.0, ci_high=0.0, alpha=alpha)
    vals = [float(v) for v in values]
    mean = statistics.fmean(vals)
    if len(vals) == 1:
        return BootstrapCI(n=1, mean=round(mean, 6), ci_low=round(mean, 6), ci_high=round(mean, 6), alpha=alpha)

    rng = random.Random(seed)
    n = len(vals)
    means = sorted(
        statistics.fmean(vals[rng.randrange(n)] for _ in range(n))
        for _ in range(n_resamples)
    )
    lo_i = max(0, int((alpha / 2.0) * n_resamples))
    hi_i = min(n_resamples - 1, int((1.0 - alpha / 2.0) * n_resamples) - 1)
    return BootstrapCI(
        n=n,
        mean=round(mean, 6),
        ci_low=round(means[lo_i], 6),
        ci_high=round(means[hi_i], 6),
        alpha=alpha,
    )


def paired_bootstrap_test(
    metric: str,
    system_a: str,
    system_b: str,
    a_by_qid: Mapping[str, float | None],
    b_by_qid: Mapping[str, float | None],
    *,
    n_resamples: int = 2000,
    alpha: float = 0.05,
    seed: int = 42,
) -> PairedSignificance | None:
    """Paired bootstrap CI and two-sided sign-flip permutation p-value for mean(A) - mean(B)."""
    shared_qids = sorted(
        qid for qid in set(a_by_qid) & set(b_by_qid)
        if a_by_qid[qid] is not None and b_by_qid[qid] is not None
    )
    if not shared_qids:
        return None

    a_vals = [float(a_by_qid[qid]) for qid in shared_qids]  # type: ignore[arg-type]
    b_vals = [float(b_by_qid[qid]) for qid in shared_qids]  # type: ignore[arg-type]
    diffs = [a - b for a, b in zip(a_vals, b_vals, strict=True)]
    mean_a = statistics.fmean(a_vals)
    mean_b = statistics.fmean(b_vals)
    obs_delta = mean_a - mean_b

    n = len(diffs)
    rng = random.Random(seed)
    boot_deltas = sorted(
        statistics.fmean(diffs[rng.randrange(n)] for _ in range(n))
        for _ in range(n_resamples)
    )
    lo_i = max(0, int((alpha / 2.0) * n_resamples))
    hi_i = min(n_resamples - 1, int((1.0 - alpha / 2.0) * n_resamples) - 1)
    ci_low = boot_deltas[lo_i]
    ci_high = boot_deltas[hi_i]

    # Exact paired sign-flip (randomization) two-sided p-value under H0: delta == 0.
    # Avoids zero-variance edge cases cleanly.
    if all(abs(d) <= 1e-12 for d in diffs):
        p_value = 1.0
    else:
        rng_perm = random.Random(seed + 1)
        extreme = 0
        abs_obs = abs(obs_delta)
        for _ in range(n_resamples):
            perm_mean = statistics.fmean(d if rng_perm.getrandbits(1) else -d for d in diffs)
            if abs(perm_mean) >= abs_obs - 1e-12:
                extreme += 1
        p_value = (extreme + 1) / (n_resamples + 1)

    significant = (p_value < alpha) and ((ci_low > 0.0) or (ci_high < 0.0))
    return PairedSignificance(
        metric=metric,
        system_a=system_a,
        system_b=system_b,
        n=n,
        mean_a=round(mean_a, 6),
        mean_b=round(mean_b, 6),
        delta=round(obs_delta, 6),
        ci_low=round(ci_low, 6),
        ci_high=round(ci_high, 6),
        p_value=round(p_value, 6),
        alpha=alpha,
        significant=significant,
    )
