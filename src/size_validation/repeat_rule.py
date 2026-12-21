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
