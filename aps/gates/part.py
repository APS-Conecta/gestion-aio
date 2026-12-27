# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Runs one part of a folder's unit tests, for machines or processes to share them: `part.py <folder> <part> <parts>`,
the first part being 0. Each test class unittest finds in the folder is whole in one part, the largest dealt first, each
to the part with the fewest tests: together the parts are always every test."""

import sys
import unittest

part, parts = map(int, sys.argv[2:])
classes = [c for file in unittest.defaultTestLoader.discover(sys.argv[1]) for c in file]
shares = [unittest.TestSuite() for _ in range(parts)]
for each in sorted(classes, key=lambda c: c.countTestCases(), reverse=True):
    min(shares, key=unittest.TestSuite.countTestCases).addTest(each)
ran = unittest.TextTestRunner(verbosity=2).run(shares[part])
sys.exit(not (classes and ran.wasSuccessful()))
