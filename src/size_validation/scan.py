"""Purely local scan. No access to any external service."""
from decimal import Decimal
import json, math, re, itertools
from collections import defaultdict, Counter
from .repeat_rule import comparable_axis, repeated, joint_repeats
from .rules import category_flags, specials, shoe_pair
from .outliers import outlier, MEASURES
from .rules import PAIRS, FIELDS, RING, SHOE, signal, conflict, spike_side, canonical_size, interval, ROLE, SEM

def read(directory, name):
    return json.loads((directory / (name + '.json')).read_text())

def fmt(x):
    return f'{x:g}'

def bounds(x, y):
    return fmt(x) if x == y else fmt(x) + '–' + fmt(y)

def tolerance(sem):
    return 0.5 if sem in SHOE else 0.1 if sem in RING else 2

def size_frames(code, label, sem):
    role = 'wrist_size' if code.startswith('wrist_size:') else ROLE.get(code, 'custom')
    if role == 'wrist_size' and sem != 'wrist_circumference':
        return
    if sem == 'wrist_circumference':
        if role not in ('glove', 'wrist_size'):
            return
        role = 'glove'
        sem = 'palm_length'
    allowed = {'shoe': SHOE, 'sock': SHOE, 'ring': RING, 'head': {'head_circumference'}, 'glove': {'hand_circumference', 'palm_length', 'palm_circumference'}}
    girth = {'chest_circumference', 'underbust_circumference', 'waist_girth', 'hip_circumference'}
    if role == 'custom':
        valid = set.union(girth, *allowed.values())
    else:
        valid = allowed.get(role, girth if role in ('bra', 'clothing', 'clothing_height') else set())
    if sem not in valid:
        return
    label = canonical_size(label)
    m = re.fullmatch('(\\d{2,3})([A-K]{1,2})', label)
    if m:
        if sem not in girth: return
        band = int(m[1])
        cup = m[2]
        yield (('bra_band' if sem == 'underbust_circumference' else 'bra_cup_' + cup) + ('_low' if band < 60 else '_high'), (band, band))
        if sem == 'chest_circumference' and len(cup) == 1:
            rank = ord(cup) - 65
            yield ('bra_same_band_' + str(band), (rank, rank))
    elif re.fullmatch('\\d+(?:\\.\\d+)?(?:-\\d+(?:\\.\\d+)?)?', label) and interval(label):
        yield ('numeric', interval(label))
    else:
        a = {'XS': -1, 'S': 0, 'M': 1, 'L': 2, 'XL': 3, '1XL': 3, **{str(i) + 'XL': i + 2 for i in range(2, 11)}, **{str(i) + 'XS': -i for i in range(2, 8)}}.get(label)
        if a is not None:
            yield ('alpha', (a, a))

def parse(a, unit, raw, defs, labels):
    dp = defs[a]
    dtype = dp['dataType'].lower()
    unit = raw.get('unit') or unit or ('length_centimeter' if dtype != 'numeric' else dp.get('unit', {}).get('primaryUnit'))
    vals = raw.get('valueCode' if dtype == 'enum' else 'value')
    if not isinstance(vals, list):
        vals = [vals]
    vals = [str(x).strip() for x in vals if x is not None and str(x).strip()]
    val = labels[a].get(vals[0]) if dtype == 'enum' and vals else vals[0] if vals else None
    if val is None or len(vals) != 1 or dtype != raw.get('dataType', '').lower():
        return None
    if dtype == 'enum' and val.lower().replace(' ', '') in ('freesize', 'onesize', 'универсальный'):
        return 'skip'
    factor = {'length_centimeter': 1, 'length_millimeter': 0.1, 'length_meter': 100, 'weight_kilogram': 1, 'weight_gram': 0.001, 'length_inch': 2.54}.get(unit)
    if not factor:
        return None
    v = re.sub('\\s+', '', val.translate(str.maketrans('–—−,', '---.')))
    m = re.fullmatch('([+-]?\\d+(?:\\.\\d+)?)(?:-([+-]?\\d+(?:\\.\\d+)?))?', v)
    if not m:
        return None
    x, y = (float(Decimal(m[1]) * Decimal(str(factor))), float(Decimal(m[2] or m[1]) * Decimal(str(factor))))
    if not (math.isfinite(x) and math.isfinite(y)):
        return None
    return (val, unit, (min(x, y), max(x, y)), x > y)

def prepare(directory):
    load = lambda name: read(directory, name)
    defs = {r['code']: json.loads(r['data_properties']) for r in load('definitions')['data'] if r['status'] == 'enabled' and r['type']=='sku'}
    labels = {r['attribute_code']: json.loads(r['labels']) for r in load('enum')['data']}
    categories = load('cat_flags')['data']
    if any(not {'id','path','leaf'} <= row.keys() for row in categories):
        raise ValueError('Для v13 нужны пути категорий. Выполните новый сбор с доступом к Trino.')
    cats = {r['id']: category_flags(r) for r in categories}
    pop = load('population')['data'][0]
    data = load('measure_pack')
    books = {-p: (a, u, n, r) for p, a, u, n, r in data if p < 0}
    prods = {p: (c, st, stock, rows) for p, c, st, stock, rows in data if p > 0}
    if not (len(prods) == pop['measure_cards'] and len(books) + len(prods) == len(data)):
        raise ValueError("Проверить число карточек и уникальность записей")
    if not all((c in cats for c, _, _, _ in prods.values())):
        raise ValueError("Не все категории распознаны")
    n = sum((len(rows) for c, st, stock, rows in prods.values()))
    if not n == pop['measure_skus'] == len({s for c, st, stock, rows in prods.values() for s, ids in rows}):
        raise ValueError("Не совпало количество уникальных SKU")
    if not sum((len(ids) for c, st, stock, rows in prods.values() for s, ids in rows)) == pop['measure_cells']:
        raise ValueError("Не совпало количество заполненных замеров")
    return (prods, books, cats, pop, defs, labels)

def scan(directory, replacements=None):
    prods, books, cats, pop, defs, labels = prepare(directory)
    pair_hints = defaultdict(set)
    repeats = []
    joint = []
    wrist = set()
    replacements = replacements or {}
    seen = set()
    size_data = read(directory, 'sizes')
    if len(size_data) != len(set((p for p, ss in size_data))) or any((len(ss) != len(set((s for s, g, sz in ss))) for p, ss in size_data)):
        raise ValueError('Повтор карточки или SKU в шкалах')
    sizes = {p: {s: (g, sz) for s, g, sz in ss} for p, ss in size_data}
    if not all((p in prods and set(axes) <= set((s for s, ids in prods[p][-1])) for p, axes in sizes.items())):
        raise ValueError("Обнаружены размеры вне проверяемых SKU")
    facts = {}
    why = defaultdict(lambda: defaultdict(set))
    other = Counter()
    hints = defaultdict(list)
    matters = defaultdict(dict)

    def flag(k, rule, msg):
        why[k][rule].add(msg)
    parsed = {i: parse(a, u, json.loads(r), defs, labels) if n == 1 else None for i, (a, u, n, r) in books.items()}
    for p, (cat, st, stock, ss) in prods.items():
        flags = cats[cat]
        pants, ring, adult = flags['pants'], flags['ring'], flags['adult']
        groups = defaultdict(lambda: defaultdict(lambda: defaultdict(lambda: defaultdict(list))))
        for s, ids in ss:
            grp, axes = sizes.get(p, {}).get(s, (None, []))
            axes = [('defined_characteristic_' + a if a.isdigit() else a, l) for a, l in axes]
            size_labels = ' | '.join(sorted(set((l for a, l in axes))))
            bysem = defaultdict(list)
            for i in ids:
                a, u, n, raw = books[i]
                sem = SEM.get(a, a)
                key = (p, s, a)
                if key in seen:
                    raise ValueError('Дубли полей')
                seen.add(key)
                if parsed[i] is None or parsed[i] == 'skip':
                    other[a, 'format' if parsed[i] is None else 'one_size'] += 1
                    continue
                val, unit, v, rev = parsed[i]
                if key in replacements:
                    if defs[a]['dataType'].lower() == 'enum':
                        raise ValueError('Для enum нужен код справочника')
                    val = str(replacements[key])
                    raw2 = dict(json.loads(raw), value=val)
                    val, unit, v, rev = parse(a, u, raw2, defs, labels)
                    if rev:
                        raise ValueError('Проверьте границы исправления')
                facts[key] = (sem, val, unit, v, rev, i, size_labels)
                reason = signal(sem, v, adult)
                if reason and reason != 'P07':
                    flag(key, reason, ('обратный интервал, ' if rev else '') + bounds(*v))
                for code in specials(sem,v,flags):
                    flag(key, code, bounds(*v))
                if rev and (not reason):
                    other[a, 'reverse_ok'] += 1
                if v[0] <= 0:
                    continue
                bysem[sem].append(key)
                for axis, label in axes:
                    role = 'wrist_size' if axis.startswith('wrist_size:') else ROLE.get(axis, 'custom')
                    if not comparable_axis(axis, role, a, sem):
                        continue
                    for family, size in size_frames(axis, label, sem):
                        if sem == 'wrist_circumference':
                            wrist.add(p)
                        groups[axis, family, grp][size][sem][v].append(key)
            for rule, (a, b, tol) in PAIRS.items():
                if rule == 'P04' and (not pants) or (rule == 'P05' and (not ring)):
                    continue
                l, r = (bysem[FIELDS[a]], bysem[FIELDS[b]])
                if len(l) != 1 or len(r) != 1:
                    continue
                i, j = (l[0], r[0])
                x, y = (facts[i][3], facts[j][3])
                matters[i][rule] = j
                matters[j][rule] = i
                if rule == 'P01':
                    code = shoe_pair(x,y,flags)
                    if code:
                        detail = f'Стопа {bounds(*x)} см, стелька {bounds(*y)} см'
                        flag(j, code, detail)
                        if code == 'P09':
                            flag(i, code, detail)
                if conflict(rule, x, y):
                    for k, partner in ((i, j), (j, i)):
                        flag(k, rule, partner[2] + '=' + facts[partner][1] + ' ' + facts[partner][2])
        variants = defaultdict(dict)
        for (axis, family, grp), cells in groups.items():
            for size, observations in cells.items():
                for sem in observations.keys() & MEASURES:
                    variants[axis,family,size,sem][grp] = tuple(observations[sem])
        for (axis, family, grp), cells in groups.items():
            for code, members in joint_repeats(cells):
                joint.append((code,members))
                for pairs in members.values():
                    for pair in pairs:
                        for k in pair:
                            flag(k,code,axis)
            stable = {size: {sem: next(iter(items)) for sem, items in bysem.items() if len(items) == 1} for size, bysem in cells.items()}
            seq = defaultdict(list)
            for sz, measures in stable.items():
                for sem, v in measures.items():
                    seq[sem].append((sz, v))
            if axis != 'defined_characteristic_38':
                for rule, (aa, bb, _) in PAIRS.items():
                    x, y = (FIELDS[aa], FIELDS[bb])
                    common = sorted((z for z, v in stable.items() if x in v and y in v))
                    for l, cur, r in zip(common, common[1:], common[2:]):
                        if any((z[0] != z[1] for z in (l, cur, r))):
                            continue
                        triples = []
                        for z in (l, cur, r):
                            a, b = (stable[z][x], stable[z][y])
                            ix = cells[z][x][a]
                            iy = cells[z][y][b]
                            if a[0] != a[1] or b[0] != b[1] or len(ix) != 1 or (len(iy) != 1) or (ix[0][1] != iy[0][1]):
                                break
                            if signal(x, a, adult) or signal(y, b, adult) or conflict(rule, a, b) != (z == cur):
                                break
                            triples.append((ix[0], iy[0], a[0], b[0]))
                        if len(triples) == 3:
                            v, q, u = triples
                            side = spike_side(rule, q[2], q[3], [((v[2], u[2]), (v[3], u[3]))])
                            pair_hints[q[0][1], rule].add(FIELDS[side] if side else '')
            for (sem, v), ssizes in repeated(cells).items():
                members = {z: tuple(cells[z][sem][v]) for z in ssizes}
                repeats.append(members)
                for sz, keys in members.items():
                    for k in keys:
                        flag(k, 'R05', axis + ' ' + sem + ' ' + bounds(*sz))
            if axis == 'defined_characteristic_38':
                continue
            for sem, series in seq.items():
                series.sort()
                tol = tolerance(sem)
                if sem in MEASURES and len(series) >= 4 and all(
                        len(obs[sem]) == 1 for obs in cells.values() if sem in obs):
                    peers = {size:[v for other,vs in variants[axis,family,size,sem].items()
                                   if other != grp for v in vs] for size,_ in series}
                    result = outlier(sem,series,peers,tol)
                    if result:
                        block,center,count = result
                        for size,v in block:
                            for k in cells[size][sem][v]:
                                flag(k,'R08',f'Медиана остальных размеров ({count}) — {bounds(*center)} см. '
                                     f'Отклонение больше 50%. Сравнений с другими вариантами — {len(peers[size])}')
                for (sz, x), (tz, y) in itertools.combinations(series, 2):
                    if sz[1] >= tz[0] or round(x[0] - y[1], 10) <= tol:
                        continue
                    for dim, v, otherdim, ov in ((sz, x, tz, y), (tz, y, sz, x)):
                        for k in cells[dim][sem][v]:
                            flag(k, 'R04', axis + ' ' + bounds(*dim) + ' ↔ ' + bounds(*otherdim) + ' (' + bounds(*ov) + ')')
                for prev, cur, nxt in zip(series, series[1:], series[2:]):
                    if any((sz[0] != sz[1] or v[0] != v[1] for sz, v in (prev, cur, nxt))):
                        continue
                    if any((signal(sem, v, adult) for sz, v in (prev, nxt))):
                        continue
                    if prev[1][0] > nxt[1][0]:
                        continue
                    for k in cells[cur[0]][sem][cur[1]]:
                        hints[k].append((prev[1][0], nxt[1][0]))
    if any((st not in ('IN_STOCK', 'RUN_OUT') for c, st, stock, rows in prods.values())):
        raise ValueError('Неожиданный статус карточки')
    if any((kind == 'format' for a, kind in other)):
        raise ValueError('Есть неоднозначные или нераспознанные поля ' + str(other))
    return dict(products=prods, books=books, population=pop, facts=facts, why=why, other=other, hints=hints, matters=matters, pair_hints=pair_hints, repeats=repeats, joint=joint, wrist=wrist, cats=cats)
