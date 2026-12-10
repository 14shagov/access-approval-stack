// Русские индикаторы статусов в списке заявок (без смены значений в БД).

frappe.listview_settings["Access Request"] = {
	add_fields: ["status", "employee_name"],
	has_indicator_for_draft: true,
	get_indicator(doc) {
		const map = {
			Pending: [__("В работе"), "orange", "status,=,Pending"],
			Approved: [__("Согласовано"), "green", "status,=,Approved"],
			Rejected: [__("Отклонено"), "red", "status,=,Rejected"],
		};
		return map[doc.status] || [__(doc.status || ""), "gray", `status,=,${doc.status}`];
	},
};
