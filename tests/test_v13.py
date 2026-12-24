import csv
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from size_validation import charts, demo, rules
from size_validation.collect import save
from size_validation.decisions import decide, recommendations, sources
from size_validation.outliers import outlier
from size_validation.repeat_rule import joint_repeats, joint_members
from size_validation.report import export, report
from size_validation.scan import read, scan


def flags(path, leaf='', category=1):
    return rules.category_flags(dict(id=category,path=path,leaf=leaf))


class TestV13(unittest.TestCase):
    def test_physical(self):
        self.assertEqual(len(rules.PHYSICAL),13)
        for sem,(lo,hi) in rules.PHYSICAL.items():
            self.assertFalse(rules.extreme(sem,(lo,hi)))
            self.assertFalse(rules.extreme(sem,(lo-.1,lo)))
            self.assertFalse(rules.extreme(sem,(hi,hi+.1)))
            self.assertTrue(rules.extreme(sem,(lo-.1,lo-.01)))
            self.assertTrue(rules.extreme(sem,(hi+.01,hi+.1)))
        for sem in ('neckline_diameter','body_weight','belt_width','wrist_circumference'):
            self.assertFalse(rules.extreme(sem,(999,1000)))
        self.assertFalse(rules.extreme('child_growth',(95,1901)))

    def test_clothing(self):
        for path in ['Женская одежда','Одежда / Мужская одежда / Рубашки']:
            for sem,t in rules.CLOTHING_MIN.items():
                self.assertEqual(list(rules.specials(sem,(1,t-.1),flags(path))),['F15'])
                self.assertFalse(list(rules.specials(sem,(1,t),flags(path))))
        for group in [flags('Одежда'),flags('Детские / Женская одежда'),flags('Мужская одежда','',14210)]:
            self.assertFalse(list(rules.specials('waist_girth',(20,20),group)))

    def test_gloves(self):
        for sem,t in rules.GLOVE_MAX.items():
            group = flags('Аксессуары','Перчатки')
            self.assertFalse(list(rules.specials(sem,(t,t+2),group)))
            self.assertEqual(list(rules.specials(sem,(t+.1,t+2),group)),['F16'])
            self.assertFalse(list(rules.specials(sem,(t+.1,t+2),flags('Перчатки','Варежки'))))

    def test_footwear(self):
        adult = flags('Обувь / Мужская обувь')
        child = flags('Обувь / Детская / Мужская')
        self.assertEqual(list(rules.specials('foot_length',(14,15),adult)),['P07'])
        self.assertFalse(list(rules.specials('foot_length',(14,15.1),adult)))
        self.assertFalse(list(rules.specials('foot_length',(14,15),child)))
        self.assertEqual(rules.shoe_pair((10,12),(14.1,16),child),'P08')
        self.assertFalse(rules.shoe_pair((10,12),(14,16),adult))
        self.assertFalse(rules.shoe_pair((10,12),(15,16),flags('Одежда')))
        self.assertEqual(rules.shoe_pair((14,15),(10,11),adult),'P09')
        self.assertFalse(rules.shoe_pair((14,15),(10,12),adult))
        self.assertFalse(rules.shoe_pair((14,15),(10,11),child))

    def test_combined(self):
        for sem1,sem2,code in [('foot_length','insole_length','R06'),
                               ('waist_girth','chest_circumference','R07')]:
            cells = {(i,i):{sem1:{(20,20):[(1,i,sem1)]},sem2:{(22,22):[(1,i,sem2)]}}
                     for i in range(3)}
            (actual,members), = joint_repeats(cells)
            self.assertEqual(code,actual)
            keys = {(1,i,a) for i in range(3) for a in (sem1,sem2)}
            self.assertEqual(joint_members(members,keys),keys)
            self.assertFalse(joint_members(members,keys-{(1,1,sem2)}))
            cells[1,1][sem2] = {(22,22):[(1,99,sem2)]}
            self.assertFalse(list(joint_repeats(cells)))

    def test_no_seller_gate(self):
        for code in ['F09','F15','F16','P07','P08','P09','R05','R06','R08']:
            for source in ['other','seller','unconfirmed']:
                self.assertEqual(decide({code},source,True,joint={code})[0],'Удалить')
                self.assertEqual(decide({code},source,True,mode='keep',joint={code})[0],'Оставить')
        self.assertEqual(decide({'R07'},'unconfirmed',False,joint={'R07'})[0],'Оставить')
        self.assertEqual(decide({'R07'},'other',False,joint={'R07'})[0],'Удалить')
        self.assertEqual(decide({'F14'},'other',False,physical=True)[0],'Удалить')
        self.assertEqual(decide({'F14'},'other',False)[0],'Оставить')

    def test_charts(self):
        hints,_ = charts.inspect([{'value':{'ru':'Размеры 40 42 44','uz':'Bel 90'}}],
                                  'waist_girth',{'40','42','44'})
        self.assertIn('RU — Числа совпадают с размерной шкалой SKU',hints)
        self.assertIn('UZ — Сверить мерку в тексте',hints)
        self.assertIn('изображение', charts.chart_hint('<img src="https://example.test">','child_growth',set()))
        self.assertNotIn('Сверить мерку',charts.chart_hint('Под грудью 85','chest_circumference',set()))

    def test_manual_context_and_recheck(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            demo.create(folder)
            save(folder,'origins',[])
            data = scan(folder)
            ctx = []
            rows = list(recommendations(folder,data,False,context=ctx))
            self.assertEqual(len([r for r in rows if r['action']=='Удалить']),11)
            k = (101,1010,'foot_length_text')
            check = dict(product_id=k[0],sku_id=k[1],attribute_code=k[2],
                         fingerprint=sources(folder,data)[1][k],decision='keep',evidence='Подтверждено',correct_value='')
            export(folder/'checks.csv',[check],list(check))
            second = list(recommendations(folder,data,False,folder/'checks.csv'))
            self.assertTrue(all(r['action']=='Оставить' for r in second if r['product_id']==101))

    def test_p08_and_manual(self):
        with TemporaryDirectory() as tmp:
            d = Path(tmp)
            demo.create(d)
            pack = read(d,'measure_pack')
            for item in pack:
                if item[0]<0 and item[1]=='insole_length':
                    item[4] = json.dumps(dict(dataType='NUMERIC',value=29))
            save(d,'measure_pack',pack)
            data = scan(d)
            ctx = []
            rows = list(recommendations(d,data,False,context=ctx))
            self.assertEqual([(r['attribute_code'],r['rule_codes']) for r in rows if r['product_id']==102],
                             [('insole_length','P08')])
            extra, = [r for r in ctx if r['product_id']==102]
            extra.update(decision='manual_invalid',evidence='Замер проверен отдельно',correct_value='')
            export(d/'checks.csv',[extra],list(extra))
            after = list(recommendations(d,data,False,d/'checks.csv'))
            self.assertEqual([r['action'] for r in after if r['rule_codes']=='M01'],['Удалить'])
            stats = report(d,d,data,d/'checks.csv')
            self.assertEqual(stats['rules']['M01']['total'],1)
            self.assertEqual(len(list(recommendations(d,data,False))),len(rows))


class Median(unittest.TestCase):
    def run_rule(self,values,peers=None):
        series = [((i,i),x if isinstance(x,tuple) else (x,x)) for i,x in enumerate(values)]
        return outlier('waist_girth',series,peers or {},2)

    def test_adjacent(self):
        values = [65,140,140,67,68]
        block,center,n = self.run_rule(values,{(1,1):[(66,66)]})
        self.assertEqual((len(block),center,n),(2,(67,67),3))
        self.assertFalse(self.run_rule(values,{(1,1):[(66,66),(142,142)]}))
        self.assertFalse(self.run_rule([65,140,67,140,68]))

    def test_limits(self):
        self.assertFalse(self.run_rule([99,100,101,150]))
        self.assertFalse(self.run_rule([50,99,100,101]))
        self.assertTrue(self.run_rule([49,99,100,101]))
        self.assertFalse(self.run_rule([60,60,60,200]))
        self.assertFalse(self.run_rule([60,61,150]))
        self.assertFalse(self.run_rule([60,61,150,150]))
        self.assertFalse(self.run_rule([60,70,66,150]))
        self.assertFalse(self.run_rule([10,30,35,150]))
        self.assertFalse(self.run_rule([(90,100),(100,110),(110,120),(165,200)]))
        self.assertTrue(self.run_rule([(90,100),(100,110),(110,120),(166,200)]))
