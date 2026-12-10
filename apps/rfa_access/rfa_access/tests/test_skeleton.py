"""Минимальные проверки каркаса приложения.

Запуск: bench --site <сайт> run-tests --app rfa_access
"""

import unittest


class TestAppSkeleton(unittest.TestCase):
	def test_app_is_importable(self):
		import rfa_access

		self.assertTrue(rfa_access.__version__)

	def test_hooks_are_readable(self):
		from rfa_access import hooks

		self.assertEqual(hooks.app_name, "rfa_access")
		self.assertTrue(hooks.app_title)

	def test_module_package_is_importable(self):
		import rfa_access.access_request  # noqa: F401
