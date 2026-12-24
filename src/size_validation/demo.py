"""Small artificial catalogue. All identifiers and observations are invented."""
import json
from .collect import save


def create(d):
    foot = 'foot_length_text'
    chest = 'chest_circumference_text'
    # Product, status, adult footwear, size axis, (size, author, measurements).
    examples = [
        (101,'IN_STOCK',True,'3',[(s,True,{foot:24}) for s in [38,39,40]]),
        (102,'RUN_OUT',True,'3',[(40,True,{foot:26,'insole_length':24})]),
        (103,'IN_STOCK',False,'2',[('S',True,{chest:'92–85'})]),
        (104,'RUN_OUT',False,'2',[('L',True,{chest:0})]),
        (105,'IN_STOCK',True,'3',[(s,s!=39,{foot:25}) for s in [38,39,40]]),
        (106,'IN_STOCK',True,'3',[(41,True,{foot:4})]),
        (107,'IN_STOCK',False,'2',[(s,True,{chest:94}) for s in ['S','M','L']]),
        (108,'IN_STOCK',True,'3',[(38,True,{foot:25}),(39,True,{foot:24})]),
    ]
    packs, axes, log = [], [], []
    definitions = {}
    n = 0
    for p,status,adult,axis,items in examples:
        variants, labels = [], []
        for j,(size,seller,values) in enumerate(items):
            sku = 10*p+j
            keys = []
            for code,value in values.items():
                n += 1
                numeric = code=='insole_length'
                kind = 'numeric' if numeric else 'string'
                definitions[code] = dict(code=code,type='sku',status='enabled',
                                         data_properties=json.dumps(dict(dataType=kind)))
                raw = json.dumps(dict(dataType=kind.upper(),value=value if numeric else [str(value)]))
                packs.append([-n,code,'length_centimeter',1,raw])
                log.append([code,'U',seller,raw,[sku]])
                keys.append(n)
            variants.append([sku,keys])
            labels.append([sku,1,[[axis,str(size)]]])
        packs.append([p,1 if adult else 2,status,status=='IN_STOCK',variants])
        axes.append([p,labels])
    save(d,'measure_pack',packs)
    save(d,'sizes',axes)
    save(d,'origins',log)
    save(d,'charts',[[107,json.dumps(dict(value=dict(ru='Эластичная ткань, единый размер')))]])
    save(d,'definitions',dict(data=list(definitions.values())))
    save(d,'enum',dict(data=[]))
    save(d,'cat_flags',dict(data=[dict(id=1,leaf='Кеды',path='Обувь / Женская обувь'),
                                  dict(id=2,leaf='Майки',path='Одежда / Женская одежда')]))
    save(d,'snapshots',dict(eav=dict(committed_at='Учебные данные')))
    save(d,'population',dict(data=[dict(cards=len(examples),in_stock_cards=6,run_out_cards=2,
        measure_cards=len(examples),measure_cells=n,measure_skus=sum(len(rows) for _,rows in axes))]))
