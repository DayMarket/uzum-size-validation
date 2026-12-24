from argparse import Namespace
from contextlib import redirect_stdout
import csv
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from size_validation import collect
from size_validation.__main__ import run
from size_validation.scan import read
from size_validation.report import safe


class Handoff(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)

    def make(self, source=None, previous=None):
        args = Namespace(work_dir=self.home, mode='replay' if source else 'demo',
                         source=source, previous=previous, checks=None)
        with patch.object(collect,'connection',side_effect=AssertionError('network')), redirect_stdout(io.StringIO()):
            return run(args)

    def test_demo_and_comparison(self):
        first=self.make()
        self.assertTrue(read(first,'state')['demo'])
        second=self.make(first,first)
        s=read(second,'summary')
        self.assertEqual(s['population']['total'],8)
        self.assertEqual(s['signals']['total'],7)
        self.assertEqual(s['recommendation_cards']['total'],5)
        self.assertEqual(s['comparison']['again']['total'],7)
        self.assertEqual(s['comparison']['new']['total'],0)
        self.assertEqual((first/'fields.csv').read_bytes(),(second/'fields.csv').read_bytes())
        with (second/'recommendations_fields.csv').open(encoding='utf-8-sig') as stream:
            rows=list(csv.DictReader(stream))
        self.assertEqual(len(rows),11)
        self.assertTrue(all(r['loading_approved']=='False' for r in rows))
        self.assertEqual({r['source'] for r in rows},{'other','seller'})
        html=(first/'report.html').read_text()
        data=json.loads(html.split('id="payload">')[1].split('</script>')[0])
        self.assertEqual(len(data['cards']),7)
        self.assertEqual(len(data['details']['101']),3)
        self.assertTrue((second/'disputed_cards.csv').exists())

    def test_modified_source_rejected(self):
        first=self.make()
        (first/'origins.json').write_text('[]')
        with self.assertRaises(ValueError):
            self.make(first)

    def test_atomic_product_batches(self):
        prods={p:(1,'IN_STOCK',True,[(p*10+i,[1]) for i in range(3)]) for p in range(3)}
        groups=list(collect.size_batches(prods,{1:['foot_length_text']},limit=4))
        self.assertEqual([list(b) for b in groups],[[0,1],[2]])

    def test_csv_escaping(self):
        self.assertEqual(safe('  =x'),"'  =x")
