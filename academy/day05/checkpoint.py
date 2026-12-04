# SPDX-License-Identifier: MIT
"""Test discente: python -m unittest academy.day05.checkpoint."""

import unittest

from . import starter


class Checkpoint(unittest.TestCase):
    def test_disjoint_deals(self) -> None:
        self.assertEqual(starter.audit_split(("A", "B"), ("C",)), (2, 1))

    def test_refuses_leakage_duplicates_and_empty_partitions(self) -> None:
        for train, validation in (
            (("A", "B"), ("B", "C")),
            (("A", "A"), ("C",)),
            (("A",), ("C", "C")),
            ((), ("A",)),
            (("A",), ()),
        ):
            with self.subTest(train=train, validation=validation), self.assertRaises(ValueError):
                starter.audit_split(train, validation)
