"""The service's address may only be on this machine."""

import json
import os
import unittest

from lightkeeper.common import address

CASES = os.path.join(os.path.dirname(address.__file__), "cases.json")


class AddressTests(unittest.TestCase):
    def setUp(self):
        with open(CASES, encoding="utf-8") as handle:
            self.cases = json.load(handle)["addresses"]

    def test_an_address_on_this_machine_is_read(self):
        for text, expected in self.cases["good"]:
            with self.subTest(text):
                parsed = address.parse_address(text)
                self.assertEqual({name: value for name, value in parsed._asdict().items() if value is not None}, expected)

    def test_a_read_address_can_be_written_down_and_read_again(self):
        for text, _ in self.cases["good"]:
            parsed = address.parse_address(text)
            self.assertEqual(address.parse_address(str(parsed)), parsed)

    def test_anything_else_is_refused_without_repeating_it(self):
        for text in self.cases["bad"]:
            with self.subTest(text):
                with self.assertRaises(address.BadAddress) as raised:
                    address.parse_address(text)
                self.assertNotIn("example.com", str(raised.exception))
                self.assertNotIn("secret", str(raised.exception))


if __name__ == "__main__":
    unittest.main()
