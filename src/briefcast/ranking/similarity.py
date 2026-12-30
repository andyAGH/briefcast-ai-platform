"""Vector similarity and average-linkage grouping used in ranking."""

import math
from itertools import combinations
from statistics import mean


def cosine(a, b):
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    return dot / (math.hypot(*a) * math.hypot(*b))


def group(ids, scores, threshold):
    groups = [[i] for i in ids]
    while len(groups) > 1:
        score, x, y = max(
            (mean(scores[i][j] for i in a for j in b), a, b) for a, b in combinations(groups, 2)
        )
        if score < threshold:
            break
        groups.remove(x)
        groups.remove(y)
        groups.append(sorted(x + y))
    return sorted(groups, key=lambda g: (-len(g), g))
