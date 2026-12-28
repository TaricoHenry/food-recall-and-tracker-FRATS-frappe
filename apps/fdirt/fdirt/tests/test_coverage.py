"""Nothing from the documents may be left without a test."""

from unittest import TestCase

from fdirt.tests import coverage


class TestCoverage(TestCase):
	def test_every_requirement_and_flow_has_a_test(self):
		found = coverage.claims()
		known = [key for _title, items in coverage.statements() for key in items]
		self.assertEqual(len(known), len(set(known)))
		self.assertEqual([key for key in known if key not in found], [])
		self.assertEqual(sorted(set(found) - set(known)), [])
