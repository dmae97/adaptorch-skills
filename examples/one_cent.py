"""Exercise the shipping example with an intentional one-cent error in memory."""

import unittest
from unittest.mock import patch

from examples import test_shipping


def main():
    correct_rate = test_shipping.standard_shipping

    def overcharge(rates):
        return correct_rate(rates) + 1

    with patch.object(test_shipping, "standard_shipping", overcharge):
        unittest.main(module=test_shipping)


if __name__ == "__main__":
    main()
