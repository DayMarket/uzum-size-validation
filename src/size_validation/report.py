"""Deduplicated field, card and summary reports from one set of decisions."""
from collections import Counter, defaultdict
import csv
import json
from pathlib import Path

from .collect import save
from .decisions import recommendations, REASONS
from .queries import FIELDS
from .scan import read

RULESET = 'fashion-v13'
STATUS = ('IN_STOCK','RUN_OUT')
NAMES = {x['code']:x['name'].split(',')[0].strip() for x in FIELDS}
NAMES['circumference_mm'] = 'Окружность кольца'
FIELD_COLUMNS = ('product_id product_status sku_id measurement attribute_code size_labels current_value '
                 'unit action recommended_value decision_basis evidence rule_codes reasons condition source '
                 'chart_present possible_exception hints fingerprint loading_approved').split()
CARD_COLUMNS = 'product_id product_status comparison fields sku_count recommended_fields rule_codes reasons'.split()


def safe(value):
    if isinstance(value,str) and value.lstrip().startswith(('=','+','-','@')):
        return "'"+value
    return value


def export(path, rows, columns):
    with path.open('x',encoding='utf-8-sig',newline='') as stream:
        writer = csv.DictWriter(stream,fieldnames=columns)
        writer.writeheader()
        for row in rows:
            writer.writerow({k:safe(v) for k,v in row.items()})


def baseline(previous, demo):
    if previous is None:
        return None
    prior = read(previous,'summary')
    if (prior['ruleset'] != RULESET or read(previous,'state')['status'] != 'complete'
            or prior.get('demo',False) != demo):
        raise ValueError('Нужен завершённый расчёт того же типа и версии правил')
    with (previous/'cards.csv').open(encoding='utf-8-sig') as f:
        old = {int(r['product_id']) for r in csv.DictReader(f)}
    if len(old) != prior['signals']['total']:
        raise ValueError('Неполный список карточек для сравнения')
    return old


def report(out, directory, data, checks=None, previous=None, demo=False):
    old = baseline(previous,demo)
    products = data['products']
    def counts(ids):
        by_status = Counter(products[p][1] for p in ids)
        return dict(total=len(ids), **{s:by_status[s] for s in STATUS})

    context = []
    fields = list(recommendations(directory,data,False,checks,context))
    export(out/'review_context.csv',context,
           'product_id sku_id attribute_code size_labels current_value unit fingerprint'.split())
    groups = defaultdict(set)
    index = defaultdict(list)
    for row in fields:
        p = row['product_id']
        index[p].append(row)
        row['measurement'] = NAMES[row['attribute_code']]
        for code in row['rule_codes'].split('|'):
            groups[code].add(p)
    keys = {(r['product_id'],r['sku_id'],r['attribute_code']) for r in fields}
    extras = keys - data['why'].keys()
    if (len(fields) != len(keys) or not data['why'].keys() <= keys
            or any('M01' not in r['rule_codes'] for r in fields
                   if (r['product_id'],r['sku_id'],r['attribute_code']) in extras)):
        raise ValueError('Потеря или дублирование поля')
    proposed = [r for r in fields if r['action']!='Оставить']
    if any(r['action'] not in ('Исправить','Удалить') or r['loading_approved'] for r in proposed):
        raise ValueError('Недопустимое действие в отчёте')
    cards = []
    for p, rows in index.items():
        rules = sorted({rule for r in rows for rule in r['rule_codes'].split('|')})
        cards.append(dict(product_id=p, product_status=products[p][1],
            comparison='' if old is None else 'повторная' if p in old else 'новая',
            fields=len(rows),sku_count=len({r['sku_id'] for r in rows}),
            recommended_fields=sum(r['action']!='Оставить' for r in rows),
            rule_codes='|'.join(rules), reasons=' / '.join(REASONS[r] for r in rules)))
    export(out/'fields.csv',fields,FIELD_COLUMNS)
    export(out/'cards.csv',cards,CARD_COLUMNS)
    export(out/'recommendations_fields.csv',proposed,FIELD_COLUMNS)
    export(out/'recommendations_cards.csv',(r for r in cards if r['recommended_fields']),CARD_COLUMNS)
    export(out/'disputed_fields.csv',(r for r in fields if r['action']=='Оставить'),FIELD_COLUMNS)
    export(out/'disputed_cards.csv',(r for r in cards if r['recommended_fields']<r['fields']),CARD_COLUMNS)
    pop = data['population']
    summary = dict(ruleset=RULESET,demo=demo,loading_approved=False,
        snapshot=read(directory,'snapshots')['eav']['committed_at'],
        population=dict(total=pop['cards'],IN_STOCK=pop['in_stock_cards'],RUN_OUT=pop['run_out_cards']),
        with_measurements=counts(products),signals=counts(index),
        rules={code:counts(groups[code]) for code in REASONS},
        fields=Counter(r['action'] for r in fields),sources=Counter(r['source'] for r in fields),
        recommendation_cards=counts({r['product_id'] for r in proposed}),
        recommendation_sources=Counter(r['source'] for r in proposed),
        recommendation_skus=len({r['sku_id'] for r in proposed}),recommendation_fields=len(proposed),
        disputed_cards=counts({r['product_id'] for r in fields if r['action']=='Оставить'}),
        wrist_cards_with_scale=counts(data['wrist']))
    if old is not None:
        summary['comparison'] = dict(new=counts(index.keys()-old),again=counts(index.keys()&old),
                                     absent=len(old-index.keys()))
        export(out/'new_signals.csv',(r for r in cards if r['comparison']=='новая'),CARD_COLUMNS)
        export(out/'absent.csv',({'product_id':p} for p in sorted(old-index.keys())),['product_id'])
    save(out,'summary',summary)
    render(out,summary,cards,index)
    return summary


def render(out,s,cards,index):
    rows = [('Вся база',s['population']),('С замерами',s['with_measurements']),
            ('Есть сигналы',s['signals']),('Предложены изменения',s['recommendation_cards']),
            ('Есть спорные поля',s['disputed_cards'])]
    rows += [(REASONS[r],s['rules'][r]) for r in REASONS]
    lines = ['# Проверка размеров · '+s['ruleset'],'',s['snapshot'],'','Данные карточек не менялись. Группы пересекаются.',
             '', '| Карточки | Всего | IN_STOCK | RUN_OUT |','|---|---:|---:|---:|']
    for label,item in rows:
        lines.append('| '+label+' | '+' | '.join(str(item[k]) for k in ('total',*STATUS))+' |')
    lines += ['',f"Предложено изменить {s['recommendation_fields']} полей у {s['recommendation_skus']} вариантов.",
              '', ' · '.join(f'{key} — {num}' for key,num in s['fields'].items())]
    if 'comparison' in s:
        c = s['comparison']
        lines += ['',f"Новые — {c['new']['total']}, повторные — {c['again']['total']}, больше не отобраны — {c['absent']}."]
    warning = '' if s['wrist_cards_with_scale']['total'] else 'Нет независимой шкалы для сравнения обхвата запястья.'
    lines += ['',warning,'','[Открыть отчёт](report.html) · [Карточки](cards.csv) · [Замеры](fields.csv)']
    (out/'summary.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')
    # Use a dictionary for repeated strings. Never insert source HTML in the document.
    dictionary = {}
    details = {}
    for p,items in index.items():
        details[p] = [[r['sku_id']]+[dictionary.setdefault(r[k],len(dictionary)) for k in
            ('measurement','size_labels','current_value','unit','condition','source','action',
             'decision_basis','recommended_value','rule_codes','hints')] for r in items]
    payload = dict(summary=s,cards=cards,details=details,strings=list(dictionary),rules=REASONS,warning=warning)
    template = Path(__file__).with_name('dashboard.html').read_text(encoding='utf-8')
    encoded = json.dumps(payload,ensure_ascii=False,separators=(',',':')).replace('<',r'\u003c')
    (out/'report.html').write_text(template.replace('@DATA@',encoded),encoding='utf-8')
