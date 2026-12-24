import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from size_validation import collect, queries, scan, rules
from size_validation.decisions import confirmed_repeats, decide, recommendations, sources
from size_validation.repeat_rule import TARGET
from size_validation.report import report, export

NAMES = ['Длина стопы','Длина стельки','Обхват груди','Обхват под грудью','Обхват талии',
         'Обхват бёдер','Обхват головы','Обхват кисти','Обхват ладони','Длина ладони',
         'Обхват запястья','Диаметр кольца','Окружность кольца','Рост','Диаметр горловины',
         'Ширина ремня','Масса тела']
CODES = ('foot_length insole_length chest_circumference underbust_circumference waist_girth '
         'hip_circumference head_circumference hand_circumference palm_circumference palm_length '
         'wrist_circumference ring_diameter_mm circumference_mm child_growth neckline_diameter '
         'belt_width body_weight').split()
FOOT = 'foot_length_text'


class Rules(unittest.TestCase):
    def test_table_matches_code(self):
        text = (Path(__file__).resolve().parents[1]/'README.md').read_text()
        rows = [[v.strip() for v in row.strip('|').split('|')] for row in text.splitlines()
                if row.startswith('|') and row.count('|')==8][2:]
        self.assertEqual(len(rows),len(CODES))
        self.assertEqual(set(CODES), set(rules.BROAD)|TARGET)
        number = lambda s:float(s.replace(',','.'))
        for name,sem,row in zip(NAMES,CODES,rows,strict=True):
            label,low,high,unit,deletion,repeat,tol = row
            self.assertEqual(name,label)
            self.assertEqual(unit,'кг' if sem=='body_weight' else 'мм' if sem in scan.RING else 'см')
            factor = 10 if unit=='мм' else 1
            if sem in rules.BROAD:
                limits = number(low)/factor, number(high)/factor
                self.assertEqual(limits,rules.BROAD[sem])
                self.assertFalse(scan.signal(sem,limits,False))
                self.assertEqual(scan.signal(sem,(limits[0]-.01,limits[1]),False),'F14')
                self.assertEqual(scan.signal(sem,(limits[0],limits[1]+.01),False),'F14')
            else:
                self.assertEqual((low,high),('—','—'))
            if sem in rules.PHYSICAL:
                a,b = rules.PHYSICAL[sem]
                self.assertEqual(deletion,f'< {a*factor:g} или > {b*factor:g}')
            else:
                self.assertEqual(deletion,'Только F09')
            self.assertEqual(repeat,'Да' if sem in TARGET else 'Нет')
            if sem in TARGET:
                self.assertEqual(number(tol.split()[0])/factor,scan.tolerance(sem))
                self.assertEqual(tol.split()[1],unit)
            else:
                self.assertEqual(tol,'—')

    def test_pairs_and_adult(self):
        for code,limit in [('P01',.5),('P03',1),('P04',2)]:
            self.assertFalse(scan.conflict(code,(25+limit,30),(24,25)))
            self.assertTrue(scan.conflict(code,(25+limit+.01,30),(24,25)))
        self.assertFalse(scan.conflict('P05',(1.8,1.8),(6,6)))
        self.assertTrue(scan.conflict('P05',(1.8,1.8),(6.2,6.2)))
        self.assertEqual(scan.signal('foot_length',(14,15),True),'P07')
        self.assertEqual(scan.signal('foot_length',(14,14),True),'P07')
        self.assertFalse(scan.signal('foot_length',(14,14),False))

    def test_source_and_exceptions(self):
        keys = {(s,s):[(1,s,FOOT)] for s in [38,39,40]}
        allow = {ks[0] for ks in keys.values()}
        self.assertEqual(confirmed_repeats([keys],allow),allow)
        self.assertFalse(confirmed_repeats([keys],allow-{(1,38,FOOT)}))
        self.assertEqual(decide({'R05'},'seller',True)[0],'Удалить')
        for author in ['other','unconfirmed']:
            self.assertEqual(decide({'F09'},author,False)[0],'Удалить')
        self.assertEqual(decide({'P01','R04'},'seller',False)[0],'Оставить')
        self.assertEqual(decide({'F09'},'seller',False)[0],'Удалить')
        self.assertEqual(decide({'F09'},'seller',False,mode='correct')[0],'Исправить')

    def test_precision_and_direction(self):
        def parse(text, unit):
            return scan.parse(FOOT,unit,dict(value=[text],dataType='STRING'),
                              {FOOT:dict(dataType='string')},{})
        self.assertEqual(parse('241','length_millimeter')[2],parse('24,1','length_centimeter')[2])
        self.assertEqual(parse('92–85',None)[2:],((85,92),True))
        self.assertEqual(scan.signal('chest_circumference',(85,92),False),'')
        self.assertEqual(scan.signal('child_growth',(95,1901),False),'F14')
        for v in [0,-1]:
            self.assertEqual(scan.signal('foot_length',(v,1),True),'F09')

    def test_bad_batch(self):
        with self.assertRaises(ValueError):
            collect.unpack('sizes',[dict(bucket=0,packed='[]',total=1,cards=0)])

    def test_readonly_flow(self):
        raw = json.dumps(dict(value=['24'],dataType='STRING'))
        def fake_query(directory,name,sql=None):
            sql = sql or (directory/(name+'.sql')).read_text()
            self.assertTrue(sql.startswith(('SELECT ','WITH ')))
            self.assertNotIn(';',sql)
            if name=='probe': return [{'ok':1}]
            if name=='snapshots':
                return [dict(table_key=k,snapshot_id='123',committed_at='2026-12-21 01:02:03.000 UTC')
                        for k in queries.TABLES]
            self.assertIn('FOR VERSION AS OF 123',sql)
            if name=='definitions':
                return [dict(code=c,status='enabled',type='sku',data_properties='{"dataType":"string"}')
                        for c in queries.CODES]
            if name=='axes':return [dict(code='defined_characteristic_3')]
            if name=='axis_defs':return [dict(code='defined_characteristic_3',type='sku',status='enabled')]
            if name=='population':
                return [dict(cards=1,in_stock_cards=0,run_out_cards=1,measure_cells=3,measure_cards=1,measure_skus=3)]
            if name=='cat_flags':return [dict(id=1,path='Обувь / Мужская обувь',leaf='Кеды')]
            if name=='measure_pack':
                pack=[[-1,FOOT,None,1,raw],[9,1,'RUN_OUT',False,[[s,[1]] for s in range(3)]]]
                return [dict(bucket=0,packed=json.dumps(pack),total=2,records=2)]
            if name=='sizes_batch_0':
                self.assertNotIn('@',sql)
                self.assertIn('entity_id IN (0,1,2)',sql)
                ss=[[9,[[s,1,[['3',str(38+s)]]] for s in range(3)]]]
                return [dict(bucket=0,packed=json.dumps(ss),total=1,cards=1,total_skus=3)]
            if name=='origins_0':
                audit=[[FOOT,'U',True,raw,[0,1,2]]]
                return [dict(bucket=0,packed=json.dumps(audit),total=3,n=3)]
            if name in ('bindings','enum','charts'):return []
            self.fail(name)
        with tempfile.TemporaryDirectory() as tmp, patch.object(collect,'query',fake_query):
            d=Path(tmp)
            collect.collect(d)
            data=scan.scan(d)
            collect.evidence(d,data['why'])
            stats=report(d,d,data)
            self.assertEqual(stats['fields'],{'Удалить':3})
            self.assertEqual(stats['recommendation_cards']['RUN_OUT'],1)
            fingerprint=sources(d,data)[1][9,0,FOOT]
            check=dict(product_id=9,sku_id=0,attribute_code=FOOT,fingerprint=fingerprint,
                       decision='correct',correct_value='23',evidence='Таблица, размер 38')
            export(d/'verified.csv',[check],list(check))
            output=list(recommendations(d,data,False,d/'verified.csv'))
            self.assertEqual([r['action'] for r in output],['Исправить','Оставить','Оставить'])
            collect.save(d,'charts',[[9,json.dumps({'value':{'ru':'Единый размер'}})]])
            with self.assertRaises(ValueError):
                list(recommendations(d,data,False,d/'verified.csv'))
            self.assertTrue(all(r['action']=='Удалить' for r in recommendations(d,data,False)))
            self.assertTrue(all(r['possible_exception'] for r in recommendations(d,data,False)))


if __name__ == '__main__':
    unittest.main()
