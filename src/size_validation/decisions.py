"""Field-level recommendations. No PIM output or write path."""
from collections import defaultdict
import csv
import hashlib
import html
import json
import re

from .repeat_rule import eligible_sizes
from .scan import read, scan, PAIRS, tolerance, RING, bounds
from .rules import BROAD, decimals

EXCEPTION = re.compile(r'единый размер|универсальн\w* размер|один размер|one\s*size|free\s*size|'
                       r'растяг|тянетс|эластич|округл|погрешност|cho.zil|elastik|yagona o.lcham', re.I)
REASONS = {'F09':'Ноль или отрицательное значение', 'F14':'Выход за границы мерки',
           'P07':'Взрослая обувь, замер меньше 15 см', 'R05':'Повтор мерки на 3+ размерах',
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
        elif code == 'P07':
            result.append('Весь интервал ниже 15 см')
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
    for k in data['why']:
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


def verified(path, directory, data, authors, stamps):
    """Accept only explicit, field-specific evidence. Simulate all corrections together."""
    checks, replacements = {}, {}
    if path is None:
        return checks
    with path.open(encoding='utf-8-sig', newline='') as stream:
        for row in csv.DictReader(stream):
            key = int(row['product_id']), int(row['sku_id']), row['attribute_code']
            mode, note, value = (row[col].strip() for col in ('decision','evidence','correct_value'))
            if (key in checks or stamps.get(key) != row['fingerprint'] or not note
                    or mode not in ('keep','invalid','correct','repeat')
                    or (mode == 'repeat' and 'R05' not in data['why'][key])
                    or (mode != 'keep' and authors[key] != 'seller')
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


def decide(rules, author, confirmed, has_chart, exception, mode='', typo=False):
    if author != 'seller':
        return 'Оставить', 'Автор записи другой' if author == 'other' else 'Авторство продавца не подтверждено'
    if mode == 'keep':
        return 'Оставить', 'Подтверждено исключение'
    if mode == 'correct':
        return 'Исправить', 'Точное значение подтверждено и повторно проверено'
    if mode == 'invalid':
        return 'Удалить', 'Ошибка поля подтверждена, восстановить значение нельзя'
    if 'F09' in rules:
        return 'Удалить', 'Физический замер должен быть положительным'
    if typo:
        return 'Оставить', 'Сверить возможную опечатку с источником'
    if has_chart and mode != 'repeat':
        return 'Оставить', 'Возможное исключение в таблице' if exception else 'Сверить с таблицей продавца'
    if {'F14','P07'} <= set(rules):
        return 'Удалить', 'Замер взрослой обуви ниже общих границ и меньше 15 см'
    if 'R05' in rules:
        if confirmed:
            return 'Удалить', 'Одинаковая мерка продавца на трёх или более размерах'
        return 'Оставить', 'После проверки источников и исключений нет тройки размеров'
    if 'R04' in rules or set(rules).intersection(PAIRS):
        return 'Оставить', 'Нужно установить ошибочное поле'
    return 'Оставить', 'Проверить единицы и величину замера'


def recommendations(directory, data, preview, checks_path=None):
    authors, stamps, charts = sources(directory,data)
    checks = verified(checks_path,directory,data,authors,stamps)
    exceptions = {p for p, rows in charts.items() if EXCEPTION.search(html.unescape(
                  re.sub('<[^>]+>', ' ', ' '.join(str(json.loads(raw)) for raw in rows))))}
    allowed = set()
    typos = {}
    for k, rules in data['why'].items():
        p,s,a = k
        sem, val, unit, v, rev, i, label = data['facts'][k]
        mode = checks.get(k, ('',))[0]
        if 'F14' in rules and not rev:
            adult = data['cats'][data['products'][p][0]][2]
            typos[k] = decimals(sem,v,adult,data['hints'].get(k,[]))
        if (authors[k] == 'seller' and not typos.get(k) and
                (mode == 'repeat' or (not mode and p not in charts))):
            allowed.add(k)
    repeats = confirmed_repeats(data['repeats'], allowed)
    for k,rules in sorted(data['why'].items()):
        p,s,a = k
        sem,val,unit,v,rev,i,label = data['facts'][k]
        mode,note,replacement = checks.get(k, ('','',''))
        action,basis = decide(rules,authors[k],k in repeats,p in charts,p in exceptions,mode,typos.get(k))
        if preview:
            action,basis = 'Только сигнал','Архив с неполным журналом'
        hints = [r+' — проверить '+sem for r in rules if data['pair_hints'].get((s,r)) == {sem}]
        if typos.get(k):
            hints.append('Проверить разрядность')
        yield dict(product_id=p, product_status=data['products'][p][1], sku_id=s, attribute_code=a,
                   size_labels=label, current_value=val, unit=UNITS[unit], action=action,
                   recommended_value=replacement, decision_basis=basis, evidence=note,
                   rule_codes='|'.join(sorted(rules)), reasons=' / '.join(REASONS[r] for r in sorted(rules)),
                   condition=explain(k,data), source=authors[k], chart_present=p in charts, possible_exception=p in exceptions,
                   hints=' / '.join(hints), fingerprint=stamps[k], loading_approved=False)
