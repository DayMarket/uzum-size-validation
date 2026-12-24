"""Field-level recommendations. No PIM output or write path."""
from collections import defaultdict
import csv
import hashlib
import json
import re

from .repeat_rule import eligible_sizes, joint_members
from .charts import inspect
from .scan import read, scan, PAIRS, tolerance, RING, bounds
from .rules import BROAD, PHYSICAL, GLOVE_MAX, CLOTHING_MIN, extreme, decimals

REASONS = {'F09':'Ноль или отрицательное значение', 'F14':'Выход за границы мерки',
           'F15':'Взрослая одежда, обхват ниже минимума',
           'F16':'Перчатки, превышен предел мерки',
           'P08':'Стелька длиннее стопы более чем на 2 см',
           'P09':'Обе длины до 15 см, стопа длиннее стельки более чем на 2 см',
           'R06':'Совместный повтор стопы и стельки на 3+ размерах',
           'R07':'Совместный повтор двух и более обхватов на 3+ размерах',
           'R08':'Отклонение от медианы других размеров больше 50%',
           'M01':'Подтверждённая вручную ошибка конкретного поля',
           'P07':'Взрослая обувь, длина до 15 см включительно', 'R05':'Повтор мерки на 3+ размерах',
           'R04':'Замер уменьшается с ростом размера', 'P01':'Стопа длиннее стельки',
           'P03':'Обхват под грудью больше обхвата груди', 'P04':'Внутренний шов длиннее внешнего',
           'P05':'Окружность и диаметр кольца расходятся'}
UNITS = dict(length_centimeter='см', length_millimeter='мм', length_meter='м',
             length_inch='дюйм', weight_kilogram='кг', weight_gram='г')


def explain(key, data):
    """Readable thresholds in the display units used by the guide."""
    sem = data['facts'][key][0]
    scale, unit = (10,'мм') if sem in RING else (1,'кг' if sem=='body_weight' else 'см')
    result = []
    for code in sorted(data['why'][key]):
        if code == 'F09':
            result.append('Замер должен быть больше нуля')
        elif code == 'F14':
            low,high = BROAD[sem]
            result.append(f'Ориентир {bounds(low*scale,high*scale)} {unit} включительно')
            if sem in PHYSICAL:
                a,b = PHYSICAL[sem]
                result.append(f'Удаление, если весь замер ниже {a*scale:g} или выше {b*scale:g} {unit}')
        elif code == 'P07':
            result.append('Взрослая обувь, весь замер ≤ 15 см')
        elif code == 'F15':
            result.append(f'Взрослая одежда, весь обхват < {CLOTHING_MIN[sem]} см')
        elif code == 'F16':
            result.append(f'Перчатки, весь замер > {GLOVE_MAX[sem]} см')
        elif code in {'P08','P09','R08'}:
            result.extend(sorted(data['why'][key][code]))
            if code != 'R08':
                result.append(REASONS[code])
        elif code in {'R06','R07','M01'}:
            result.append(REASONS[code])
        elif code in PAIRS:
            peer = data['matters'][key][code]
            _,value,peer_unit,*_ = data['facts'][peer]
            limit = 'большее из 3 мм и 8%' if code=='P05' else f'{PAIRS[code][2]:g} см'
            result.append(f'Связанный замер {value} {UNITS[peer_unit]}, допуск {limit}')
        elif code == 'R05':
            result.append('Полное совпадение на трёх или более непересекающихся размерах')
        elif code == 'R04':
            result.append(f'Уменьшение более чем на {tolerance(sem)*scale:g} {unit}')
    return ' / '.join(result)


def sources(directory, data):
    latest = {}
    for code, op, seller, raw, skus in read(directory, 'origins'):
        value = json.loads(raw) if raw else None
        for sku in skus:
            if (sku, code) in latest:
                raise ValueError('Несколько последних записей одного поля')
            latest[sku, code] = op, seller, value
    charts = defaultdict(list)
    for p, raw in read(directory, 'charts'):
        charts[p].append(raw)
    authors, stamps = {}, {}
    candidates = {k[0] for k in data['why']}
    for k in data['facts']:
        if k[0] not in candidates:
            continue
        p, s, a = k
        fact = data['facts'][k]
        raw = data['books'][fact[5]][3]
        op, seller, written = latest.get((s,a), (None,None,None))
        exact = op in ('I','U') and written == json.loads(raw)
        authors[k] = ('seller' if seller is True else 'other') if exact else 'unconfirmed'
        payload = [p,s,a,raw,fact[2],fact[6],sorted(charts.get(p,[]))]
        stamps[k] = hashlib.sha256(json.dumps(payload).encode()).hexdigest()
    return authors, stamps, charts


def confirmed_repeats(groups, allowed):
    result = set()
    for members in groups:
        valid = eligible_sizes(z for z, keys in members.items() if allowed.intersection(keys))
        for size in valid:
            result.update(allowed.intersection(members[size]))
    return result


def verified(path, directory, data, stamps):
    """Accept only explicit, field-specific evidence. Simulate all corrections together."""
    checks, replacements = {}, {}
    if path is None:
        return checks
    with path.open(encoding='utf-8-sig', newline='') as stream:
        for row in csv.DictReader(stream):
            key = int(row['product_id']), int(row['sku_id']), row['attribute_code']
            mode, note, value = (row[col].strip() for col in ('decision','evidence','correct_value'))
            if (key in checks or stamps.get(key) != row['fingerprint'] or not note
                    or mode not in ('keep','invalid','correct','repeat','manual_invalid')
                    or (mode != 'manual_invalid' and key not in data['why'])
                    or (mode == 'repeat' and 'R05' not in data['why'][key])
                    or bool(value) != (mode == 'correct')):
                raise ValueError('Не подтверждена проверка поля '+str(key))
            if mode == 'correct':
                replacements[key] = value
            checks[key] = mode, note, value
    if replacements:
        after = scan(directory, replacements)
        for k in replacements:
            if k in after['why'] or data['facts'][k][3] == after['facts'][k][3]:
                raise ValueError('Исправление не устраняет ошибку '+str(k))
        for k, rules in after['why'].items():
            if set(rules) - set(data['why'].get(k,{})):
                raise ValueError('После исправления появился новый сигнал '+str(k))
    return checks


def decide(rules, author, confirmed, *, mode='', typo=False,
           physical=False, joint=()):
    if mode == 'keep':
        return 'Оставить', 'Подтверждено исключение'
    if mode == 'correct':
        return 'Исправить', 'Точное значение подтверждено и повторно проверено'
    if mode in ('invalid','manual_invalid'):
        return 'Удалить', 'Ошибка поля подтверждена, восстановить значение нельзя'
    if 'F09' in rules:
        return 'Удалить', 'Физический замер должен быть положительным'
    for code in ('F15','F16','P09','P07','P08'):
        if code in rules:
            return 'Удалить', REASONS[code]
    if 'F14' in rules and physical:
        return 'Удалить', 'Весь замер за пределами порога физической правдоподобности'
    if 'R08' in rules:
        return 'Удалить', REASONS['R08']
    if 'R06' in joint:
        return 'Удалить', REASONS['R06']
    if 'R05' in rules and confirmed:
        return 'Удалить', REASONS['R05']
    if 'R07' in joint and author in ('seller','other'):
        return 'Удалить', REASONS['R07']
    if typo:
        return 'Оставить', 'Сверить возможную опечатку с источником'
    if 'R05' in rules:
        return 'Оставить', 'После исключений нет тройки размеров'
    if 'R04' in rules or set(rules).intersection(PAIRS):
        return 'Оставить', 'Нужно установить ошибочное поле'
    return 'Оставить', 'Проверить единицы и величину замера'


def recommendations(directory, data, preview, checks_path=None, context=None):
    authors, stamps, charts = sources(directory,data)
    checks = verified(checks_path,directory,data,stamps)
    if checks:
        why = data['why'].copy()
        for k,(mode,_,_) in checks.items():
            if mode == 'manual_invalid':
                why[k] = {**why.get(k,{}), 'M01':{'Подтверждено вручную'}}
        data = dict(data, why=why)
    if context is not None:
        for p,s,a in sorted(stamps.keys()-data['why'].keys()):
            _,val,unit,_,_,_,label = data['facts'][p,s,a]
            context.append(dict(product_id=p,sku_id=s,attribute_code=a,current_value=val,
                                size_labels=label,unit=UNITS[unit],fingerprint=stamps[p,s,a]))
    allowed = set(data['why']) - {k for k,(mode,_,_) in checks.items() if mode in ('keep','correct')}
    repeats = confirmed_repeats(data['repeats'], allowed)
    logged = {k for k in allowed if authors[k] in ('seller','other')}
    joint = defaultdict(set)
    logged_pairs = set()
    matching = {k for k in data['why'] if authors[k] in ('seller','other')}
    for code, members in data['joint']:
        if code == 'R07':
            logged_pairs.update(joint_members(members,matching))
        for k in joint_members(members, logged if code=='R07' else allowed):
            joint[k].add(code)
    # R07 is only reported for confirmed pairs. R05 remains independent.
    why = data['why'].copy()
    for k,rules in why.items():
        if 'R07' in rules and k not in logged_pairs:
            why[k] = {c:v for c,v in rules.items() if c != 'R07'}
    data = dict(data,why=why)
    sizes = defaultdict(set)
    for (p,s,a),fact in data['facts'].items():
        if p in charts:
            sizes[p].update(re.findall(r'\d+(?:[.,]\d+)?',fact[6]))
    parsed = {p:[json.loads(raw) for raw in rows] for p,rows in charts.items()}
    cache = {}
    for k,rules in sorted(data['why'].items()):
        p,s,a = k
        sem,val,unit,v,rev,i,label = data['facts'][k]
        mode,note,replacement = checks.get(k, ('','',''))
        adult = data['cats'][data['products'][p][0]]['adult']
        typo = []
        if 'F14' in rules and not rev and re.fullmatch(r'\+?\d+',val.strip()):
            typo = decimals(sem,v,adult,data['hints'].get(k,[]))
        if (p,sem) not in cache:
            cache[p,sem] = inspect(parsed.get(p,[]),sem,sizes[p])
        chart_hints,exception = cache[p,sem]
        action,basis = decide(rules,authors[k],k in repeats,mode=mode,typo=typo,
                              physical=extreme(sem,v),joint=joint[k])
        if preview:
            action,basis = 'Только сигнал','Архив с неполным журналом'
        hints = [r+' — проверить '+sem for r in rules if data['pair_hints'].get((s,r)) == {sem}]
        hints.extend(chart_hints)
        if exception:
            hints.append('Возможное исключение в таблице')
        if typo:
            hints.append('Сверить разрядность, возможный замер в см — '+', '.join(f'{t:g}' for t in typo))
        yield dict(product_id=p, product_status=data['products'][p][1], sku_id=s, attribute_code=a,
                   size_labels=label, current_value=val, unit=UNITS[unit], action=action,
                   recommended_value=replacement, decision_basis=basis, evidence=note,
                   rule_codes='|'.join(sorted(rules)), reasons=' / '.join(REASONS[r] for r in sorted(rules)),
                   condition=explain(k,data), source=authors[k], chart_present=p in charts, possible_exception=exception,
                   hints=' / '.join(hints), fingerprint=stamps[k], loading_approved=False)
