"""Physical units are cm and kg internally. Ring thresholds are displayed in mm."""
import math
import re

SEM = {'belt_width': 'belt_width',
 'belt_width_fashion': 'belt_width',
 'chest_circumference_text': 'chest_circumference',
 'child_growth_text': 'child_growth',
 'defined_characteristic_43': 'wrist_circumference',
 'defined_characteristic_44': 'bracelet_length',
 'defined_characteristic_45': 'palm_circumference',
 'filter_1235': 'jewelry_length',
 'filter_2140': 'head_circumference',
 'foot_length_text': 'foot_length',
 'hand_circumference_text': 'hand_circumference',
 'head_circumference_text': 'head_circumference',
 'hip_circumference_text': 'hip_circumference',
 'jewelry_bracelet_length': 'bracelet_length',
 'palm_length_text': 'palm_length',
 'underbust_circumference_text': 'underbust_circumference',
 'waist_girth_text': 'waist_girth',
 'weight_kg_fashion': 'body_weight'}

BROAD = {'belt_width': (0.1, 30),
 'body_weight': (1, 350),
 'chest_circumference': (20, 300),
 'child_growth': (20, 250),
 'circumference_mm': (1.5, 16),
 'foot_length': (5, 45),
 'hand_circumference': (3, 80),
 'head_circumference': (20, 90),
 'hip_circumference': (15, 350),
 'insole_length': (5, 50),
 'neckline_diameter': (1, 80),
 'palm_circumference': (3, 80),
 'palm_length': (2, 50),
 'ring_diameter_mm': (0.5, 5),
 'underbust_circumference': (15, 250),
 'waist_girth': (15, 300)}

ROLE = {'defined_characteristic_10': 'shoe',
 'defined_characteristic_11': 'clothing',
 'defined_characteristic_12': 'belt',
 'defined_characteristic_13': 'shoe',
 'defined_characteristic_14': 'shoe',
 'defined_characteristic_15': 'clothing_height',
 'defined_characteristic_16': 'clothing',
 'defined_characteristic_17': 'clothing',
 'defined_characteristic_18': 'clothing',
 'defined_characteristic_19': 'clothing',
 'defined_characteristic_2': 'clothing',
 'defined_characteristic_20': 'clothing',
 'defined_characteristic_21': 'ring',
 'defined_characteristic_22': 'ring',
 'defined_characteristic_23': 'head',
 'defined_characteristic_24': 'clothing',
 'defined_characteristic_26': 'bra',
 'defined_characteristic_27': 'sock',
 'defined_characteristic_28': 'clothing',
 'defined_characteristic_29': 'clothing',
 'defined_characteristic_3': 'shoe',
 'defined_characteristic_30': 'clothing',
 'defined_characteristic_37': 'shoe',
 'defined_characteristic_38': 'shoe',
 'defined_characteristic_39': 'shoe',
 'defined_characteristic_4': 'shoe',
 'defined_characteristic_40': 'clothing_height',
 'defined_characteristic_41': 'clothing',
 'defined_characteristic_42': 'clothing',
 'defined_characteristic_45': 'glove',
 'defined_characteristic_46': 'glove',
 'defined_characteristic_47': 'glove',
 'defined_characteristic_48': 'clothing',
 'defined_characteristic_5': 'shoe',
 'defined_characteristic_6': 'shoe',
 'defined_characteristic_7': 'shoe',
 'defined_characteristic_8': 'shoe',
 'defined_characteristic_9': 'shoe',
 'filter_2140': 'head',
 'filter_4418': 'sock'}

PAIRS = {'P01': ('foot', 'insole', 0.5),
 'P03': ('under', 'chest', 1),
 'P04': ('inner', 'outer', 2),
 'P05': ('diameter', 'circumference', None)}

FIELDS = {'chest': 'chest_circumference',
 'circumference': 'circumference_mm',
 'diameter': 'ring_diameter_mm',
 'foot': 'foot_length',
 'inner': 'inseam_length',
 'insole': 'insole_length',
 'outer': 'outseam_length',
 'under': 'underbust_circumference'}

RING = {'ring_diameter_mm', 'circumference_mm'}

SHOE = {'foot_length', 'insole_length'}

def interval(text, factor=1.0):
    text = re.sub(r'\s+', '', str(text).translate(str.maketrans('–—−', '---'))).replace(',', '.')
    m = re.fullmatch(r'([+-]?\d+(?:\.\d+)?)(?:-([+-]?\d+(?:\.\d+)?))?', text)
    if not m:
        return None
    low, high = float(m[1])*factor, float(m[2] or m[1])*factor
    return (low, high) if math.isfinite(low) and math.isfinite(high) and low <= high else None

def canonical_size(label):
    label = re.sub(r'\s+', '', label.strip().upper()).translate(str.maketrans('ХМАВСЕНКОРТ', 'XMABCEHKOPT'))
    m = re.fullmatch(r'(X{2,10})([LS])', label)
    return str(len(m[1])) + 'X' + m[2] if m else label

def signal(sem, bounds, adult):
    lo, hi = sorted(bounds)
    if lo <= 0:
        return "F09"
    if sem in BROAD:
        lower, upper = BROAD[sem]
        if lo < lower or hi > upper:
            return "F14"
    if adult and sem in SHOE and hi <= 15:
        return "P07"
    return ""

def conflict(rule, a, b):
    if rule == "P05":
        low, high = math.pi*a[0], math.pi*a[1]
        return b[0] > high + max(.3, .08*high) or b[1] < low - max(.3, .08*low)
    return a[0] > b[1] + PAIRS[rule][2]

def decimals(sem, bounds, adult, brackets):
    """Only an isolated missing separator in an oversized integer, no extrapolation."""
    lo, hi = bounds
    if (not brackets or lo != hi or sem not in BROAD or lo <= BROAD[sem][1]
            or not float(lo).is_integer() or sem in RING):
        return []
    return [v for v in (lo/10, lo/100)
            if not signal(sem, (v, v), adult) and all(l < v < h for l, h in brackets)]

def spike_side(rule, x, y, evidence):
    """Require agreement on every usable scale. Never infer a replacement here."""
    votes = set()
    for (l, h), (m, n) in evidence:
        if l > h or m > n:
            return None
        def outside(v, low, high, field):
            tol = .1 if field in RING else .5 if field in SHOE else 2
            return v < low-tol or v > high+tol
        a, b, _ = PAIRS[rule]
        if outside(x, l, h, FIELDS[a]) and m <= y <= n:
            votes.add(a)
        elif outside(y, m, n, FIELDS[b]) and l <= x <= h:
            votes.add(b)
        else:
            return None
    return next(iter(votes)) if len(votes) == 1 else None

CLOTHING_MIN = {'chest_circumference':50, 'hip_circumference':50,
                'waist_girth':40, 'underbust_circumference':40}
GLOVE_MAX = {'palm_length':35, 'hand_circumference':45,
             'palm_circumference':45, 'wrist_circumference':45}
PHYSICAL = {s:(low, 2*high) for s,(low,high) in BROAD.items()
            if s not in {'neckline_diameter','belt_width','body_weight'}}


def category_flags(row):
    path = (row['path'] or '').lower()
    leaf = (row['leaf'] or '').lower()
    adult = not re.search('детск|девоч|мальчик|младен|новорожд|малыш', path)
    footwear = 'обув' in path
    return dict(
        pants=bool(re.search('брюк|джинс|штан|комбинезон|шорт|леггинс|лосин',path)),
        ring='кольца' in path and 'серьги' not in path,
        footwear=footwear,
        adult=adult and footwear and bool(re.search('женск|мужск',path)),
        clothing=adult and row['id'] != 14210 and any(
            part.strip() in {'женская одежда','мужская одежда'} for part in path.split('/')),
        gloves='перчат' in leaf)


def extreme(sem, v):
    return sem in PHYSICAL and (v[1] < PHYSICAL[sem][0] or v[0] > PHYSICAL[sem][1])


def specials(sem, v, flags):
    if flags['clothing'] and sem in CLOTHING_MIN and v[1] < CLOTHING_MIN[sem]:
        yield 'F15'
    if flags['gloves'] and sem in GLOVE_MAX and v[0] > GLOVE_MAX[sem]:
        yield 'F16'
    if flags['adult'] and sem in SHOE and v[0] > 0 and v[1] <= 15:
        yield 'P07'


def shoe_pair(foot, insole, flags):
    if flags['footwear'] and round(insole[0] - foot[1], 10) > 2:
        return 'P08'
    if flags['adult'] and max(foot[1],insole[1]) <= 15 and round(foot[0] - insole[1], 10) > 2:
        return 'P09'
    return ''
