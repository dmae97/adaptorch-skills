"""Two successful unittest commands. Only one exercises the shipping rule."""

import unittest


def standard_shipping(rates):
    return rates["standard"]


class MissingRates(unittest.TestCase):
    rates = None

    def test_shipping(self):
        if self.rates is None:
            self.skipTest("rate table missing")
        self.assertEqual(standard_shipping(self.rates), 500)


class WithRates(MissingRates):
    def setUp(self):
        self.rates = {"standard": 500}
