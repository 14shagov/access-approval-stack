// При повторном переходе на страницу отчёта внутри SPA обновляем данные автоматически
// (в Frappe v16 QueryReport.load() пропускает refresh, если имя отчёта не изменилось).

frappe.query_reports["Access Request Summary"] = {
	filters: [],
	onload(report) {
		if (!report?.page?.wrapper) return;
		$(report.page.wrapper)
			.off("show.rfa_summary")
			.on("show.rfa_summary", () => {
				const [view, name] = frappe.get_route();
				if (view === "query-report" && name === "Access Request Summary" && report.report_name === name) {
					report.refresh();
				}
			});
	},
};
