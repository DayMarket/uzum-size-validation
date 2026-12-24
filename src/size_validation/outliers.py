"""R08. One unambiguous block of adjacent sizes within a comparable variant."""
from collections import Counter
from statistics import median

from .rules import BROAD, CLOTHING_MIN, SHOE

MEASURES = set(CLOTHING_MIN) | SHOE | {'head_circumference'}


def direction(v, center):
    if round(v[0] - 1.5 * center[1], 10) > 0:
        return 1
    if round(v[1] - 0.5 * center[0], 10) < 0:
        return -1
    return 0


def outlier(sem, series, peers, tolerance):
    """series is sorted, peers maps each size to other variants' intervals."""
    n = len(series)
    if sem not in MEASURES or n < 4 or any(a[0][1] >= b[0][0] for a,b in zip(series,series[1:])):
        return None
    values = [v for _,v in series]
    if max(v[0] for v in values) <= 1.5 * min(v[1] for v in values):
        return None
    lo,hi = BROAD[sem]
    answer = None
    for width in range(1, min(n-3, (n-1)//2)+1):
        for start in range(n-width+1):
            end = start+width
            ref = values[:start]+values[end:]
            if any(v[0]<lo or v[1]>hi for v in ref) or max(Counter(ref).values())>=3:
                continue
            high_water = 0
            for low, high in ref:
                if round(high_water - high, 10) > tolerance:
                    break
                high_water = max(high_water,low)
            else:
                center = tuple(median(edge) for edge in zip(*ref))
                if any(direction(v,center) for v in ref):
                    continue
                block = series[start:end]
                side = direction(block[0][1],center)
                if not side or any(direction(v,center)!=side for _,v in block):
                    continue
                if any(direction(v,peer)!=side for size,v in block for peer in peers.get(size,())):
                    continue
                if answer is not None:
                    return None
                answer = (block,center,len(ref))
    return answer
