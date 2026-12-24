"""Single-measure repeat signals. Group by product, scale, family and variant before use."""
SHOES = {'foot_length', 'insole_length'}
BODY = {'chest_circumference', 'underbust_circumference', 'hip_circumference',
        'waist_girth', 'head_circumference', 'hand_circumference', 'palm_circumference'}
INITIAL = SHOES | BODY
ADDED = {'wrist_circumference', 'palm_length', 'ring_diameter_mm', 'circumference_mm'}
TARGET = INITIAL | ADDED


def comparable_axis(axis, role, attribute, semantic):
    # The same field cannot serve both as the size scale and as the measured value.
    if axis == attribute or semantic not in TARGET:
        return False
    if semantic == 'wrist_circumference':
        return role in {'wrist_size', 'glove'}
    if semantic == 'palm_length':
        return role in {'glove', 'custom'}
    if semantic in {'ring_diameter_mm', 'circumference_mm'}:
        return role in {'ring', 'custom'}
    return True  # The caller still filters by measurement family and normalized scale.



MIN_SIZES = 3


def eligible_sizes(sizes):
    """Only intervals that themselves participate in a disjoint triple."""
    sizes = set(sizes)
    if len(sizes) < MIN_SIZES:
        return set()
    result = set()
    for current in sizes:
        adjacent = [s for s in sizes if s[1] < current[0] or s[0] > current[1]]
        if len(adjacent) >= 2 and min(s[1] for s in adjacent) < max(s[0] for s in adjacent):
            result.add(current)
    return result


def repeated(group):
    """group[size_interval][semantic] contains the set of normalized measurement intervals."""
    index = {}
    for size, measurements in group.items():
        for sem, values in measurements.items():
            if sem not in TARGET or len(values) != 1:
                continue
            value = next(iter(values))
            if value[0] > 0 and value[0] <= value[1]:
                index.setdefault((sem, value), set()).add(size)
    return {key: valid for key, sizes in index.items() if (valid := eligible_sizes(sizes))}


def joint_repeats(cells):
    """Require the same SKU for both measurements at each eligible size."""
    from itertools import combinations
    from collections import defaultdict
    girths = BODY | {'wrist_circumference'}
    by_pair = defaultdict(lambda: defaultdict(list))
    for size, fields in cells.items():
        by_sku = defaultdict(list)
        for sem, values in fields.items():
            if len(values) != 1 or sem not in girths | SHOES:
                continue
            value, keys = next(iter(values.items()))
            for key in keys:
                by_sku[key[1]].append((sem, value, key))
        for observations in by_sku.values():
            for (a, x, i), (b, y, j) in combinations(sorted(observations),2):
                if a == b or (a in SHOES) != (b in SHOES):
                    continue
                by_pair[a,x,b,y][size].append((i,j))
    for (a,x,b,y), sizes in by_pair.items():
        valid = eligible_sizes(sizes)
        if valid:
            yield 'R06' if a in SHOES else 'R07', {z:sizes[z] for z in valid}


def joint_members(members, allowed):
    remaining = {z:[pair for pair in pairs if all(k in allowed for k in pair)]
                 for z,pairs in members.items()}
    valid = eligible_sizes(z for z,pairs in remaining.items() if pairs)
    return {key for z in valid for pair in remaining[z] for key in pair}
