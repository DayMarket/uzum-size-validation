"""Execute generated read-only statements and validate packed result sets."""
from contextlib import closing
import hashlib
import json
import os
import re

from . import queries
from .scan import read, prepare, SEM
from .repeat_rule import TARGET


def save(directory, name, value):
    path = directory / (name + '.json')
    tmp = path.with_suffix('.json.tmp')
    tmp.write_text(json.dumps(value, ensure_ascii=False, allow_nan=False), encoding='utf-8')
    tmp.replace(path)


def connection():
    import trino
    env = os.environ
    if not env.get('TRINO_HOST') or not env.get('TRINO_USER'):
        raise ValueError('Нужны TRINO_HOST и TRINO_USER')
    scheme = env.get('TRINO_HTTP_SCHEME','https')
    method = env.get('TRINO_AUTH','none')
    if scheme not in ('http','https') or (scheme != 'https' and method != 'none'):
        raise ValueError('Проверьте протокол. Авторизация требует HTTPS')
    auth = None
    if method == 'oauth':
        auth = trino.auth.OAuth2Authentication()
    elif method == 'basic':
        if not env.get('TRINO_PASSWORD'):
            raise ValueError('Отсутствует TRINO_PASSWORD')
        auth = trino.auth.BasicAuthentication(env['TRINO_USER'],env['TRINO_PASSWORD'])
    elif method != 'none':
        raise ValueError('Неизвестный TRINO_AUTH')
    return trino.dbapi.connect(
        host=env['TRINO_HOST'], user=env['TRINO_USER'], auth=auth,
        http_scheme=scheme, port=int(env.get('TRINO_PORT',443 if scheme=='https' else 8080)),
        catalog=env.get('TRINO_CATALOG','dwh-iceberg'), schema=env.get('TRINO_SCHEMA','silver'),
        verify=env.get('TRINO_CA_BUNDLE') or True, request_timeout=120, max_attempts=1,
        source='uzum_size_validation_readonly')


def query(directory, name, sql=None):
    path = directory / (name + '.sql')
    if sql is not None:
        path.write_text(sql, encoding='utf-8')
    sql = path.read_text(encoding='utf-8')
    if not sql.startswith(('SELECT ', 'WITH ')) or ';' in sql:
        raise ValueError('Допускается один запрос на чтение')
    print('Trino · '+name,flush=True)
    with closing(connection()) as conn, closing(conn.cursor()) as cursor:
        cursor.execute(sql)
        columns = [c[0] for c in cursor.description]
        if len(set(columns)) != len(columns):
            raise ValueError('Повтор названия колонки')
        rows = [dict(zip(columns,row,strict=True)) for row in cursor]
        receipt = dict(name=name, query_id=cursor.query_id, row_count=len(rows),
                       sql_sha256=hashlib.sha256(sql.encode()).hexdigest())
    with (directory/'queries.jsonl').open('a',encoding='utf-8') as log:
        print(json.dumps(receipt),file=log)
    return rows


def size_batches(products, books, limit=66000):
    """Keep every product in one batch, including all its colours."""
    targets = {}
    for p, (_,_,_,rows) in products.items():
        skus = [s for s,ids in rows if any(SEM.get(books[i][0],books[i][0]) in TARGET for i in ids)]
        if skus:
            targets[p] = skus
    batch = {}
    count = 0
    for p,skus in sorted(targets.items(),key=lambda item:min(item[1])):
        batch[p] = skus
        count += len(skus)
        if count >= limit:
            yield batch
            batch = {}
            count = 0
    if batch:
        yield batch


def sizes(directory):
    products, books, *_ = prepare(directory)
    template = (directory/'sizes_template.sql').read_text(encoding='utf-8')
    records = []
    for i,batch in enumerate(size_batches(products,books)):
        skus = {s for group in batch.values() for s in group}
        if any(type(x) is not int for x in skus.union(batch)):
            raise ValueError('Ожидались числовые идентификаторы')
        sql = template.replace('@PRODUCTS@',','.join(map(str,batch)))
        sql = sql.replace('@SKUS@',','.join(map(str,sorted(skus))))
        for p,rows in unpack('sizes',query(directory,f'sizes_batch_{i}',sql)):
            if p not in batch or any(s not in skus for s,_,_ in rows):
                raise ValueError('Лишние строки в блоке размеров')
            records.append([p,rows])
    return records

def unpack(name, rows):
    records = []
    count = 0
    for row in rows:
        data = json.loads(row['packed'])
        n = sum(len(x[4]) for x in data) if name == 'origins' else len(data)
        col = {'measure_pack':'records', 'sizes':'cards'}.get(name, 'n')
        if n != row[col]:
            raise ValueError('Неверный размер блока ' + name)
        count += n
        records.extend(data)
    if any(row['total'] != count for row in rows) or len({r['bucket'] for r in rows}) != len(rows):
        raise ValueError('Неполная выгрузка ' + name)
    if name == 'sizes':
        n = sum(len(ss) for p, ss in records)
        if any(row['total_skus'] != n for row in rows):
            raise ValueError('Не совпало количество SKU со шкалами')
    return records


def collect(directory):
    if query(directory, 'probe', 'SELECT 1 AS ok') != [{'ok':1}]:
        raise ValueError('DWH недоступен')
    rows = query(directory, 'snapshots', queries.snapshots())
    pins = {r['table_key']:r for r in rows}
    if len(pins) != len(rows) or set(pins) != set(queries.TABLES):
        raise ValueError('Не получен полный набор снимков')
    for row in rows:
        if not row['snapshot_id'].isdigit() or not re.fullmatch(r'[0-9. :+-]+(?:UTC)?',row['committed_at']):
            raise ValueError('Проверить формат снимка')
    save(directory, 'snapshots', pins)
    for name, sql in queries.metadata(pins).items():
        save(directory, name, dict(data=query(directory, name, sql)))
    queries.build(directory)
    save(directory, 'axis_defs', dict(data=query(directory, 'axis_defs')))
    queries.build(directory)
    for name in ['bindings', 'population', 'enum', 'cat_flags']:
        save(directory, name, dict(data=query(directory, name)))
    pop, = read(directory, 'population')['data']
    if not pop['cards'] or pop['cards'] != pop['in_stock_cards'] + pop['run_out_cards']:
        raise ValueError('Проверить полноту базы и разбивку по статусам')
    save(directory,'measure_pack',unpack('measure_pack',query(directory,'measure_pack')))
    save(directory,'sizes',sizes(directory))


def evidence(directory, keys):
    pins = read(directory, 'snapshots')
    by_sku = {}
    for key in sorted(keys):
        by_sku.setdefault(key[1], []).append(key)
    skus = sorted(by_sku)
    origins = []
    for start in range(0, len(skus), 65000):
        batch = [key for s in skus[start:start+65000] for key in by_sku[s]]
        rows = query(directory, f'origins_{start}', queries.origins(pins,batch))
        origins.extend(unpack('origins', rows))
    if keys and not origins:
        raise ValueError('Пустой журнал авторства при наличии сигналов')
    save(directory, 'origins', origins)
    rows = query(directory, 'charts', queries.charts(pins, keys)) if keys else []
    save(directory, 'charts', unpack('charts',rows))
