"""Build read-only queries against the snapshots obtained in this run."""
from pathlib import Path
import json
from .rules import ROLE, SEM
from .repeat_rule import TARGET

FIELDS = json.loads(Path(__file__).with_name("fields.json").read_text(encoding="utf-8"))
CODES = {item["code"] for item in FIELDS}
FILLED = "(coalesce(any_match(try(cast(json_extract(raw,'$.valueCode') AS array(varchar))),v->nullif(trim(v),'') IS NOT NULL),false)\nOR coalesce(any_match(try(cast(json_extract(raw,'$.value') AS array(varchar))),v->nullif(trim(v),'') IS NOT NULL),false)\nOR nullif(trim(try(json_extract_scalar(raw,'$.value'))),'') IS NOT NULL)"
SCHEMA='"dwh-iceberg".silver_uzum_sx_assortment_app_db_assortment.'
NAMES={'eav':'public_entity_attribute_value','attribute':'public_attribute','binding':'public_infomodel_attribute','infomodel':'public_infomodel','enum':'public_attribute_enum_value','category':'public_category_master','custom':'public_custom_characteristic','custom_value':'public_custom_characteristic_value'}
def table(k, pins):
    name=SCHEMA+NAMES[k] if k in NAMES else '"dwh-iceberg".silver_apidb_kazanexpress.public_'+k
    return name+' FOR VERSION AS OF '+pins[k]['snapshot_id']
def q(v):return 'NULL' if v is None else "'"+str(v).replace("'","''")+"'"
def codes(values):return ','.join(q(v) for v in values)

TABLES = {**NAMES, 'audit': 'public_audit_log', 'product': 'public_product', 'sku': 'public_sku'}


def snapshots():
    parts = []
    for key, name in TABLES.items():
        schema = '"dwh-iceberg".silver_apidb_kazanexpress.' if key in ('product','sku') else SCHEMA
        parts.append(f"""SELECT '{key}' table_key, CAST(snapshot_id AS VARCHAR) snapshot_id,
 CAST(committed_at AS VARCHAR) committed_at FROM (SELECT * FROM {schema}"{name}$snapshots"
 ORDER BY committed_at DESC LIMIT 1)""")
    return ' UNION ALL '.join(parts)


def metadata(pins):
    t = lambda k: table(k, pins)
    return {
        'definitions': f"""SELECT code,status,type,data_properties,count(*) OVER() total
 FROM {t('attribute')} WHERE code IN ({codes(sorted(CODES))})
 AND coalesce(_change_operation_type,'')<>'d' ORDER BY code""",
        'axes': f"""SELECT DISTINCT attribute_code AS code FROM {t('binding')}
 WHERE variation_axis_allowed AND coalesce(_change_operation_type,'')<>'d' ORDER BY 1"""
    }


def build(D):
    get = lambda k: json.loads((D/(k+'.json')).read_text())
    definitions = get('definitions')['data']
    if len(definitions) != len(CODES) or {d['code'] for d in definitions} != CODES:
        raise ValueError('Проверить изменения в справочнике размерных полей')
    if not get('axes')['data']:
        raise ValueError('Не найдены шкалы размеров')
    pins=get('snapshots')
    enabled_fields=[r for r in get('definitions')['data'] if r['status']=='enabled' and r['type']=='sku']
    enabled={a['code'] for a in enabled_fields}
    M=sorted(r['code']for r in FIELDS if r['code'] in enabled and r['kind']=='measurement')
    axes=sorted(set(r['code'] for r in get('axes')['data'])|set(ROLE))
    C=codes
    t=lambda k: table(k,pins)
    def put(name,s):(D/(name+'.sql')).write_text(s)
    def base(measure):
     attrs=C(M if measure else sorted(enabled))
     return f"""WITH links AS (
     SELECT c.id category_id,b.attribute_code,arbitrary(b.unit) binding_unit, bool_or(b.variation_axis_allowed) variation
     FROM {t('category')} c JOIN {t('infomodel')} i ON i.code=c.infomodel_code AND i.archived_at IS NULL
     JOIN {t('binding')} b ON b.infomodel_id=i.id
     WHERE c.active AND c.status='ACTIVE' AND coalesce(c._change_operation_type,'')<>'d' AND coalesce(i._change_operation_type,'')<>'d' AND coalesce(b._change_operation_type,'')<>'d' AND b.attribute_code IN ({C(sorted(enabled|set(axes)))}) GROUP BY 1,2 HAVING count(*)=1
    ), sk AS (
     SELECT s.id sku_id,p.id product_id,p.category_id,p.is_in_stock,p.product_status
     FROM {t('product')} p JOIN {t('sku')} s ON p.id=s.product_id
     WHERE p.blocked=false AND p.deleted=false AND p.removed_from_market=false AND p.product_status IN ('IN_STOCK','RUN_OUT') AND coalesce(p._change_operation_type,'')<>'d'
     AND s.status='ACTIVE' AND coalesce(s._change_operation_type,'')<>'d'
    ), ev AS (
     SELECT entity_id sku_id,attribute_code,max(attribute_value) raw,count(DISTINCT attribute_value) n
     FROM {t('eav')} WHERE entity_type='SKU' AND attribute_code IN ({attrs}) AND coalesce(_change_operation_type,'')<>'d' GROUP BY 1,2
    ), facts AS (
     SELECT sk.*,e.attribute_code,e.raw,e.n,l.binding_unit FROM ev e JOIN sk ON sk.sku_id=e.sku_id JOIN links l ON l.category_id=sk.category_id AND l.attribute_code=e.attribute_code
     WHERE {FILLED}
    )"""
    put('population',base(False)+f""" SELECT count(distinct product_id) cards,
     count(distinct if(product_status='IN_STOCK',product_id,null)) in_stock_cards,
     count(distinct if(product_status='RUN_OUT',product_id,null)) run_out_cards,count(distinct if(is_in_stock,product_id,null)) stocked,count(distinct if(not is_in_stock,product_id,null)) no_stock,count(distinct sku_id) skus,count(*) cells,count(distinct attribute_code) codes,count(distinct if(attribute_code IN ({C(M)}),product_id,null)) measure_cards,count(distinct if(attribute_code NOT IN ({C(M)}),product_id,null)) size_cards,count(distinct if(attribute_code IN ({C(M)}),sku_id,null)) measure_skus,count_if(attribute_code IN ({C(M)})) measure_cells,count_if(n<>1) ambiguous FROM facts""")
    put('bindings',base(False).split('), sk AS')[0]+""") SELECT attribute_code,count(*) categories,count_if(variation) varying FROM links GROUP BY 1 ORDER BY 1""")
    put('axis_defs',f"""SELECT code,status,type FROM {t('attribute')} WHERE code IN ({C(axes)}) AND coalesce(_change_operation_type,'')<>'d'""")
    put('categories',f"""SELECT c.id,lower(array_join(array_agg(json_extract_scalar(a.name,'$.ru') ORDER BY pos),' / ')) path FROM {t('category')} c CROSS JOIN UNNEST(c.mpath) WITH ORDINALITY AS p(id,pos) JOIN {t('category')} a ON p.id=a.id WHERE c.active AND c.status='ACTIVE' AND coalesce(c._change_operation_type,'')<>'d' AND coalesce(a._change_operation_type,'')<>'d' GROUP BY 1""")
    put('cat_flags',"""WITH paths AS ("""+(D/'categories.sql').read_text()+"""), flags AS (SELECT id,regexp_like(path,'брюк|джинс|штан|комбинезон|шорт|леггинс|лосин') pants, (path LIKE '%кольца%' AND path NOT LIKE '%серьги%') ring, (path LIKE '%обув%' AND regexp_like(path,'женск|мужск') AND NOT regexp_like(path,'детск|мальчик|девоч')) adult FROM paths) SELECT pants,ring,adult,json_format(cast(array_agg(id) AS json)) ids,count(*) n FROM flags GROUP BY 1,2,3""")
    enumcodes=[a['code']for a in enabled_fields if a['code'] in M and json.loads(a['data_properties'])['dataType']=='enum']
    put('enum',f"""SELECT attribute_code,json_format(cast(map_agg(code,json_extract_scalar(value,'$.ru')) AS json)) labels,count(*) n FROM {t('enum')} WHERE attribute_code IN ({C(enumcodes) or 'NULL'}) AND coalesce(_change_operation_type,'')<>'d' GROUP BY 1""")
    if not (D/'axis_defs.json').exists():return
    active_axes={r['code'] for r in get('axis_defs')['data'] if r['type']=='sku' and r['status']=='enabled'}
    native=sorted(set(ROLE)&active_axes)
    other=sorted(active_axes-set(ROLE)-{r['code'] for r in FIELDS if r['kind']=='size_label'})
    mcodes=sorted(code for code in M if SEM.get(code, code) in TARGET)
    if not native or not mcodes:
        raise ValueError('Нет активных шкал или целевых полей')
    axis=f""", targets AS (
     SELECT product_id,sku_id,category_id FROM sk WHERE product_id IN (@PRODUCTS@)
    ), labels AS (
     SELECT s.product_id,s.sku_id,
     CASE WHEN regexp_like(lower(trim(json_extract_scalar(cc.name,'$.ru'))),'^размер (браслета|запястья)$')
     THEN 'wrist_size:'||e.attribute_code ELSE e.attribute_code END k,
     CASE WHEN b.variation AND e.attribute_code IN ({C(native)}) THEN json_extract_scalar(ev.value,'$.ru')
     WHEN cc.id IS NOT NULL AND (regexp_like(lower(trim(json_extract_scalar(cc.name,'$.ru'))),'^(размер|размеры|размер одежды|размер обуви|размер носков|размер перчаток|размер кольца|размер браслета|размер запястья)$') OR regexp_like(lower(trim(json_extract_scalar(cc.name,'$.uz'))),'^(o.lcham|olcham|razmer|razmeri)$')) THEN coalesce(json_extract_scalar(cv.title,'$.ru'),json_extract_scalar(cv.title,'$.uz'),cv.value) END label,
     e.attribute_value raw,
     coalesce(try(json_array_length(json_extract(e.attribute_value,'$.valueCode'))),try(json_array_length(json_extract(e.attribute_value,'$.identifiers'))),0) cnt
     FROM (SELECT entity_id,attribute_code,attribute_value,entity_type,_change_operation_type FROM {t('eav')} WHERE entity_id IN (@SKUS@)) e JOIN targets s ON s.sku_id=e.entity_id AND e.entity_type='SKU' AND coalesce(e._change_operation_type,'')<>'d'
     LEFT JOIN links b ON b.category_id=s.category_id AND b.attribute_code=e.attribute_code
     LEFT JOIN {t('enum')} ev ON ev.attribute_code=e.attribute_code AND ev.code=try(json_extract_scalar(e.attribute_value,'$.valueCode[0]')) AND coalesce(ev._change_operation_type,'')<>'d'
     LEFT JOIN {t('custom')} cc ON cc.id=try_cast(regexp_extract(e.attribute_code,'^custom_characteristic_([0-9]+)$',1) AS bigint) AND cc.product_id=s.product_id AND coalesce(cc._change_operation_type,'')<>'d'
     LEFT JOIN {t('custom_value')} cv ON cv.id=try_cast(json_extract_scalar(e.attribute_value,'$.identifiers[0]') AS bigint) AND cv.characteristic_id=cc.id AND coalesce(cv._change_operation_type,'')<>'d'
     WHERE e.attribute_code IN ({C(native+other)}) OR starts_with(e.attribute_code,'custom_characteristic_')
    ), vars AS (
     SELECT product_id,sku_id,
     array_sort(array_agg(k||'='||raw) FILTER(WHERE label IS NULL OR cnt<>1)) context_keys,
     array_agg(ARRAY[regexp_replace(k,'^defined_characteristic_',''),label]) FILTER(WHERE cnt=1 AND label IS NOT NULL) sizes
     FROM labels GROUP BY 1,2 HAVING count(*)=count(DISTINCT k)
    ), grouped AS (
     SELECT product_id,sku_id,dense_rank() OVER(PARTITION BY product_id ORDER BY context_keys) grp,sizes FROM vars WHERE cardinality(sizes)>0
    ), records AS (
     SELECT product_id,array_agg(ARRAY[cast(sku_id AS json),cast(grp AS json),cast(sizes AS json)]) vals,count(*) n FROM grouped GROUP BY 1
    ) SELECT mod(product_id,256) bucket,count(*) cards,sum(n) skus,json_format(cast(array_agg(ARRAY[cast(product_id AS json),cast(vals AS json)]) AS json)) packed,sum(count(*)) OVER() total,sum(sum(n)) OVER() total_skus FROM records GROUP BY 1"""
    put('sizes_template',base(True).split('), ev AS (')[0]+')'+axis)
    # Encode identical attribute payloads once. Preserve exact raw text and all SKU memberships.
    put('measure_pack',base(True)+""", coded AS (
     SELECT *,dense_rank() OVER(ORDER BY attribute_code,binding_unit,n,raw) rid FROM facts
    ), grouped AS (
     SELECT product_id,category_id,product_status,is_in_stock,sku_id,rid,
     arbitrary(attribute_code) attr,arbitrary(binding_unit) unit,arbitrary(raw) payload,arbitrary(n) copies,
     array_agg(rid) as keys_array
     FROM coded GROUP BY GROUPING SETS ((product_id,category_id,product_status,is_in_stock,sku_id),(rid))
    ), records AS (
     SELECT coalesce(product_id,-rid) record_id,IF(rid IS NULL,
     ARRAY[cast(product_id AS json),cast(category_id AS json),cast(product_status AS json),cast(is_in_stock AS json),cast(array_agg(ARRAY[cast(sku_id AS json),cast(keys_array AS json)]) AS json)],
     ARRAY[cast(-rid AS json),cast(arbitrary(attr) AS json),cast(arbitrary(unit) AS json),cast(arbitrary(copies) AS json),cast(arbitrary(payload) AS json)]) vals
     FROM grouped GROUP BY product_id,category_id,product_status,is_in_stock,rid
    ) SELECT mod(abs(record_id),256) bucket,count(*) records,json_format(cast(array_agg(vals) AS json)) packed,sum(count(*)) OVER() total FROM records GROUP BY 1""")


def origins(pins, ids):
    # Restrict to candidate SKU and attribute keys. Do not export actor IDs.
    skus=','.join("'"+str(s)+"'" for s in sorted({s for p,s,a in ids}))
    attributes=codes(sorted({a for p,s,a in ids}))
    end=min(pins[k]['committed_at'] for k in ('audit','eav'))
    return f"""WITH ranked AS (
     SELECT root_id,entity_id,operation,coalesce(starts_with(changed_by,'seller-'),false) seller,
     json_format(json_extract(new_values,'$.attribute_value')) written,
     row_number() OVER(PARTITION BY root_id,entity_id ORDER BY changed_at DESC,id DESC) rn
     FROM "dwh-iceberg".silver_uzum_sx_assortment_app_db_assortment.public_audit_log FOR VERSION AS OF {pins['audit']['snapshot_id']}
     WHERE root_entity='sku' AND entity='entity_attribute_value' AND root_id IN ({skus}) AND entity_id IN ({attributes})
     AND changed_at<=TIMESTAMP '{end}' AND coalesce(_change_operation_type,'')<>'d'
     AND (operation='D' OR json_extract(new_values,'$.attribute_value') IS NOT NULL)
    ), g AS (SELECT entity_id,operation,seller,written,array_agg(cast(root_id AS bigint)) ids FROM ranked WHERE rn=1 GROUP BY 1,2,3,4)
    SELECT mod(rowno,128) bucket,sum(cardinality(ids)) n,json_format(cast(array_agg(ARRAY[cast(entity_id AS json),cast(operation AS json),cast(seller AS json),cast(written AS json),cast(ids AS json)]) AS json)) packed,sum(sum(cardinality(ids))) OVER() total FROM (SELECT *,row_number() OVER() rowno FROM g) GROUP BY 1"""


def charts(pins, ids):
    pids=','.join(map(str,sorted({p for p,s,a in ids})))
    pin=pins['eav']['snapshot_id']
    return f"""SELECT mod(entity_id,128) bucket,count(*) n,json_format(cast(array_agg(ARRAY[cast(entity_id AS json),cast(attribute_value AS json)]) AS json)) packed,sum(count(*)) OVER() total FROM "dwh-iceberg".silver_uzum_sx_assortment_app_db_assortment.public_entity_attribute_value FOR VERSION AS OF {pin} WHERE entity_type='PRODUCT' AND entity_id IN ({pids}) AND attribute_code='product_size_chart' AND coalesce(_change_operation_type,'')<>'d' GROUP BY 1"""
