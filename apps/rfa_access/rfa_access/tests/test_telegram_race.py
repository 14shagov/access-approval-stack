"""Гонки: последнее использование кода приглашения и одновременные решения."""

import multiprocessing
import unittest

import frappe

from rfa_access.access_request import telegram
from rfa_access.tests.helpers import IVAN, MARIA, cleanup_requests, make_request

INTEGRATION = "activepieces-svc@example.local"


def _child(sites_path, site, action, payload, start, queue):
	import frappe as child

	child.init(site=site, sites_path=sites_path)
	child.connect()
	try:
		start.wait(timeout=30)
		child.set_user(INTEGRATION if action != "bind" else "Administrator")
		if action == "bind":
			result = telegram.bind(**payload)
		else:
			result = telegram.decide_from_telegram(**payload)
		child.db.commit()
		queue.put(("ok", result.get("result")))
	except Exception as exc:  # noqa: BLE001
		queue.put(("error", type(exc).__name__))
	finally:
		child.db.rollback()
		child.destroy()


def _run_pair(action, first_payload, second_payload):
	context = multiprocessing.get_context("spawn")
	queue = context.Queue()
	start = context.Event()
	sites_path, site = frappe.local.sites_path, frappe.local.site
	processes = [
		context.Process(target=_child, args=(sites_path, site, action, first_payload, start, queue)),
		context.Process(target=_child, args=(sites_path, site, action, second_payload, start, queue)),
	]
	for process in processes:
		process.start()
	start.set()
	for process in processes:
		process.join(timeout=60)
	outcomes = [queue.get(timeout=10) for _ in range(2)]
	return outcomes


class TestTelegramRaces(unittest.TestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		cleanup_requests()
		frappe.db.delete("Telegram Binding")
		frappe.db.delete("Telegram Invite")

	def tearDown(self):
		frappe.set_user("Administrator")
		cleanup_requests()
		frappe.db.delete("Telegram Binding")
		frappe.db.delete("Telegram Invite")

	def test_invite_last_use_race(self):
		invite = telegram.create_invite(MARIA, days=1, max_uses=1)
		frappe.db.commit()

		outcomes = _run_pair(
			"bind",
			{"code": invite, "telegram_user_id": "2001", "chat_id": "2001", "chat_type": "private"},
			{"code": invite, "telegram_user_id": "2002", "chat_id": "2002", "chat_type": "private"},
		)

		kinds = sorted(outcome for status, outcome in outcomes if status == "ok")
		errors = [outcome for status, outcome in outcomes if status == "error"]
		self.assertEqual(kinds, ["bound"])
		self.assertEqual(errors, ["TelegramBindError"])
		self.assertEqual(
			frappe.db.count("Telegram Binding", {"is_active": 1}),
			1,
			f"ожидалась одна привязка, получено: {outcomes}",
		)
		self.assertEqual(frappe.db.get_value("Telegram Invite", invite, "used_count"), 1)

	def test_opposite_decisions_race_same_user(self):
		# Две привязки Марии решают противоположно: применяется ровно одно решение.
		invite = telegram.create_invite(MARIA, days=1, max_uses=2)
		code = frappe.db.get_value("Telegram Invite", invite, "code")
		telegram.bind(code, "1002", "1002", "private")
		telegram.bind(code, "1003", "1003", "private")
		doc = make_request(IVAN, employee_user=IVAN)
		frappe.db.commit()

		outcomes = _run_pair(
			"decide",
			{"name": doc.name, "decision": "Approved", "telegram_user_id": "1002"},
			{"name": doc.name, "decision": "Rejected", "telegram_user_id": "1003"},
		)

		ok = [outcome for status, outcome in outcomes if status == "ok"]
		errors = sorted(outcome for status, outcome in outcomes if status == "error")
		self.assertEqual(ok, ["applied"], f"ожидалось одно применение: {outcomes}")
		self.assertEqual(errors, ["AccessRequestAlreadyDecided"])

		# Свежая транзакция: дочерние процессы коммитили в своих соединениях.
		frappe.db.rollback()
		status_value = frappe.db.get_value("Access Request", doc.name, "status")
		self.assertIn(status_value, ("Approved", "Rejected"))
		comments = frappe.get_all(
			"Comment",
			filters={"reference_doctype": "Access Request", "reference_name": doc.name},
			pluck="content",
		)
		decisions = [c for c in comments if "Согласовано" in (c or "") or "Отклонено" in (c or "")]
		self.assertEqual(len(decisions), 1)

	def test_different_actors_race(self):
		# Мария — автор (решать нельзя), Дмитрий — согласующий. Гонка разных акторов.
		from rfa_access.tests.helpers import DMITRY

		maria_invite = telegram.create_invite(MARIA, days=1, max_uses=1)
		dmitry_invite = telegram.create_invite(DMITRY, days=1, max_uses=1)
		telegram.bind(frappe.db.get_value("Telegram Invite", maria_invite, "code"), "1002", "1002", "private")
		telegram.bind(frappe.db.get_value("Telegram Invite", dmitry_invite, "code"), "1003", "1003", "private")

		doc = make_request(MARIA, employee_user=IVAN)  # approver = dmitry
		self.assertEqual(doc.approver, DMITRY)
		frappe.db.commit()

		outcomes = _run_pair(
			"decide",
			{"name": doc.name, "decision": "Approved", "telegram_user_id": "1002"},
			{"name": doc.name, "decision": "Rejected", "telegram_user_id": "1003"},
		)

		ok = [outcome for status, outcome in outcomes if status == "ok"]
		errors = [outcome for status, outcome in outcomes if status == "error"]
		self.assertEqual(ok, ["applied"], f"ожидалось одно применение: {outcomes}")
		# Второй участник после блокировки видит уже обработанную заявку (AlreadyDecided)
		# либо отказ по авторству, если успел прочитать Pending раньше.
		self.assertEqual(len(errors), 1, f"ожидался один отказ: {outcomes}")
		self.assertIn(errors[0], ("AccessRequestSelfDecision", "AccessRequestAlreadyDecided"))
		frappe.db.rollback()
		self.assertEqual(frappe.db.get_value("Access Request", doc.name, "status"), "Rejected")
		self.assertEqual(frappe.db.get_value("Access Request", doc.name, "decided_by"), DMITRY)
