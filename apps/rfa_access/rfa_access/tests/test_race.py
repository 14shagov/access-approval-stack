"""Настоящая гонка: два процесса одновременно решают одну заявку.

Каждый процесс — отдельный интерпретатор Python с собственным соединением к MariaDB.
Оба стартуют по общему событию и вызывают `apply_decision`; проверяем, что применился
ровно один (второй получает `already_applied` или отказ), а итоговое состояние в базе
согласовано с историей.

Frappe в дочернем процессе инициализируется заново (`frappe.init` + `frappe.connect`),
поэтому моки не используются: это настоящая конкуренция транзакций за строку.
"""

import multiprocessing
import unittest

import frappe

from rfa_access.tests.helpers import IVAN, MARIA, cleanup_requests, make_request

DECISION = "Approved"


def _worker(sites_path: str, site: str, name: str, actor: str, start, queue) -> None:
	import frappe as child_frappe

	child_frappe.init(site=site, sites_path=sites_path)
	child_frappe.connect()
	try:
		start.wait(timeout=20)
		from rfa_access.access_request.decisions import apply_decision

		result = apply_decision(name, DECISION, actor)
		child_frappe.db.commit()
		queue.put(("ok", result.get("result")))
	except Exception as exc:  # noqa: BLE001 - в тесте нужен тип ошибки
		queue.put(("error", type(exc).__name__))
	finally:
		child_frappe.db.rollback()
		child_frappe.destroy()


class TestConcurrentDecision(unittest.TestCase):
	def tearDown(self):
		frappe.set_user("Administrator")
		cleanup_requests()
		frappe.db.commit()

	def test_two_processes_apply_exactly_once(self):
		cleanup_requests()
		doc = make_request(IVAN, employee_user=IVAN, services=("Jira",))
		# заявка должна быть видна дочерним процессам
		frappe.db.commit()

		context = multiprocessing.get_context("spawn")
		queue = context.Queue()
		start = context.Event()
		args = (frappe.local.sites_path, frappe.local.site, doc.name, MARIA, start, queue)
		processes = [context.Process(target=_worker, args=args) for _ in range(2)]

		for process in processes:
			process.start()
		start.set()
		for process in processes:
			process.join(timeout=60)
			self.assertEqual(process.exitcode, 0)

		outcomes = [queue.get(timeout=10) for _ in range(2)]
		kinds = [outcome for status, outcome in outcomes if status == "ok"]
		errors = [outcome for status, outcome in outcomes if status == "error"]

		self.assertEqual(
			sorted(kinds),
			["already_applied", "applied"],
			f"ожидался ровно один applied, получено: {outcomes}",
		)
		self.assertEqual(errors, [])

		# Дочерние процессы писали в отдельных соединениях: закрываем текущую
		# транзакцию, иначе REPEATABLE READ отдаст снимок, снятый до их коммита.
		frappe.db.rollback()
		state = frappe.db.get_value(
			"Access Request", doc.name, ["status", "decided_by"], as_dict=True, cache=False
		)
		self.assertEqual(state.status, DECISION)
		self.assertEqual(state.decided_by, MARIA)

		approvals = frappe.get_all(
			"Comment",
			filters={"reference_doctype": "Access Request", "reference_name": doc.name},
			pluck="content",
		)
		self.assertEqual(len([c for c in approvals if "Согласовано" in (c or "")]), 1)
