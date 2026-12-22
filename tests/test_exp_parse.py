import unittest

from maple_tools.exp_parse import parse_exp_text


class ParseExpTextTest(unittest.TestCase):
    def check(self, text, exp, percent, needed=None):
        r = parse_exp_text(text)
        self.assertEqual(r.exp, exp, f"exp from {text!r}")
        if percent is None:
            self.assertIsNone(r.percent, f"percent from {text!r}")
        else:
            self.assertAlmostEqual(r.percent, percent, places=2, msg=f"percent from {text!r}")
        self.assertEqual(r.needed, needed, f"needed from {text!r}")

    def test_classic_bracket_format(self):
        self.check("EXP 1234567 [45.67%]", 1234567, 45.67)

    def test_bracket_misread_as_paren(self):
        self.check("EXP 1234567 [45.67%)", 1234567, 45.67)

    def test_thousands_separators(self):
        self.check("1,234,567 [45.67%]", 1234567, 45.67)
        self.check("1.234.567 (45.67%)", 1234567, 45.67)

    def test_comma_decimal_percent(self):
        self.check("EXP. 987654 (12,34%)", 987654, 12.34)

    def test_slash_format_derives_percent(self):
        self.check("EXP 12345 / 50000", 12345, 24.69, needed=50000)

    def test_letter_lookalikes(self):
        self.check("EXP l2345 [1O.5%]", 12345, 10.5)

    def test_percent_only(self):
        self.check("45.67%", None, 45.67)

    def test_missing_percent_sign_in_brackets(self):
        self.check("EXP 5555 [12.34]", 5555, 12.34)

    def test_real_classic_world_reads(self):
        # strings Windows OCR actually produced from the live client
        self.check("' 402,336 72.40%", 402336, 72.40)
        self.check("'402,336 (72.40%)", 402336, 72.40)
        self.check("403.127 72.ss‰z", 403127, 72.55)  # '%' mangled, 5 read as s

    def test_zero_at_level_start(self):
        self.check("EXP 0 [0.00%]", 0, 0.0)

    def test_does_not_take_tail_of_long_number_as_percent(self):
        r = parse_exp_text("12345%")
        self.assertIsNone(r.percent)

    def test_rejects_percent_over_100(self):
        self.assertIsNone(parse_exp_text("EXP 10 [123.45%]").percent)

    def test_empty(self):
        r = parse_exp_text("")
        self.assertFalse(r.ok)
        self.assertFalse(parse_exp_text("EXP").ok)


if __name__ == "__main__":
    unittest.main()
