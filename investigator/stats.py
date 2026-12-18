"""Descriptive contrasts for pairs of aligned daily series."""

import numpy as np


def _pearson_arrays(
    x: np.ndarray,
    y: np.ndarray,
) -> float:
    if len(x) < 2 or np.std(x) <= 1e-15 or np.std(y) <= 1e-15:
        return float("nan")
    return float(np.corrcoef(x, y)[0, 1])


def difference_in_differences(**cells):
    att = (cells["post_treated"] - cells["pre_treated"]) - (
        cells["post_control"] - cells["pre_control"]
    )
    return round(float(att), 6)
