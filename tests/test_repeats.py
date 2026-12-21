import unittest
from size_validation.repeat_rule import repeated, eligible_sizes, comparable_axis, ADDED, TARGET


class TestRepeats(unittest.TestCase):
    def test_minimum_and_membership(self):
        self.assertFalse(eligible_sizes([(40,40),(42,42)]))
        self.assertEqual(eligible_sizes([(38,44),(38,38),(40,40),(42,42)]),
                         {(38,38),(40,40),(42,42)})
        self.assertFalse(eligible_sizes([(38,39),(39,40),(40,41)]))
        groups = {(i,i):{'foot_length':{(25,25)},'inseam_length':{(80,80)}} for i in [40,41,42]}
        self.assertEqual(list(repeated(groups)),[('foot_length',(25,25))])
        self.assertFalse(repeated(dict(list(groups.items())[:2])))

    def test_single_foot(self):
        group={(i,i):{'foot_length':{(23,23)},'insole_length':{(i-14,i-14)}} for i in [38,39,40]}
        self.assertEqual(list(repeated(group)),[('foot_length',(23,23))])

    def test_added_fields(self):
        self.assertEqual(len(TARGET),13)
        for sem in ADDED:
            group={(i,i):{sem:{(17,17)}} for i in [40,42,44]}
            self.assertEqual(list(repeated(group)),[(sem,(17,17))])
        self.assertFalse(comparable_axis('defined_characteristic_43','wrist_size','defined_characteristic_43','wrist_circumference'))
        self.assertFalse(comparable_axis('defined_characteristic_21','ring','defined_characteristic_43','wrist_circumference'))
        self.assertTrue(comparable_axis('defined_characteristic_46','glove','defined_characteristic_43','wrist_circumference'))
        self.assertFalse(comparable_axis('defined_characteristic_45','glove','defined_characteristic_45','palm_circumference'))
        self.assertTrue(comparable_axis('defined_characteristic_21','ring','circumference_mm','circumference_mm'))
        self.assertFalse(comparable_axis('defined_characteristic_3','shoe','palm_length_text','palm_length'))

    def test_exceptions(self):
        measurements={m:{(60,60)} for m in ['child_growth','garment_length','sleeve_length_sm',
                      'inseam_length','outseam_length','boot_shaft_circumference']}
        self.assertFalse(repeated({(i,i):measurements for i in [40,42,44]}))

    def test_ambiguous_and_intervals(self):
        group={(42,42):{'waist_girth':{(64,68),(67,69)}},
               (44,44):{'waist_girth':{(64,68)}},(46,46):{'waist_girth':{(64,70)}}}
        self.assertFalse(repeated(group))
