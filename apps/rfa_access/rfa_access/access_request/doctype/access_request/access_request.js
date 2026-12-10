// Frappe v16 использует write для рендера полей и кнопки Save даже при вставке.
// Адаптируем только экземпляр новой формы: копия perm не меняет метаданные,
// кэш прав Desk или права сервера, где вставка проверяет create.
function enableNewRequestForm(frm) {
	const perm = frm.perm[0];
	if (!frm.is_new() || !perm.create || perm.write || frm.read_only || frappe.boot.read_only) {
		return false;
	}
	frm.perm = [{ ...perm, write: 1 }, ...frm.perm.slice(1)];
	return true;
}

const STATUS_LABELS = {
	Pending: "В работе",
	Approved: "Согласовано",
	Rejected: "Отклонено",
};

const STATUS_COLORS = {
	Pending: "orange",
	Approved: "green",
	Rejected: "red",
};

function localizeStatusField(frm) {
	frm.set_df_property("status", "options", [
		{ value: "Pending", label: __("В работе") },
		{ value: "Approved", label: __("Согласовано") },
		{ value: "Rejected", label: __("Отклонено") },
	]);
	const label = STATUS_LABELS[frm.doc.status];
	if (label) {
		const ctrl = frm.fields_dict.status;
		if (ctrl && ctrl.disp_area) {
			$(ctrl.disp_area).text(__(label));
		}
		if (!frm.is_new()) {
			frm.page.set_indicator(__(label), STATUS_COLORS[frm.doc.status] || "gray");
		}
	}
}

frappe.ui.form.on("Access Request", {
	setup(frm) {
		frm.set_query("employee", () => ({
			query: "rfa_access.access_request.employee.search_employees",
		}));
	},
	before_load(frm) {
		enableNewRequestForm(frm);
	},
	refresh(frm) {
		// При повторном открытии несохранённого документа before_load не вызывается.
		if (enableNewRequestForm(frm)) {
			frm.refresh_fields();
			frm.toolbar.set_primary_action();
		}
		frm.toggle_display("employee_name", false); // Имя уже показывает сам Link; Data нужен списку.
		localizeStatusField(frm);

		if (
			frm.is_new() || frm.doc.status !== "Pending" || !frappe.user.has_role("Access Approver") ||
			frm.doc.approver !== frappe.session.user || frm.doc.owner === frappe.session.user
		) {
			return;
		}
		frm.add_custom_button(__("Согласовать"), () => decide(frm, "Approved"), __("Решение"));
		frm.add_custom_button(__("Отклонить"), () => decide(frm, "Rejected"), __("Решение"));
	},
});

function decide(frm, decision) {
	const send = (comment) => {
		frappe.call({
			method: "rfa_access.api.decide_access_request",
			type: "POST",
			args: {
				name: frm.doc.name,
				decision: decision,
				comment: comment || null,
			},
			freeze: true,
			freeze_message: __("Применяю решение…"),
			callback: (response) => {
				const result = response.message || {};
				if (result.result === "already_applied") {
					frappe.show_alert({ message: __("Решение уже было применено"), indicator: "orange" });
				} else {
					frappe.show_alert({ message: __("Решение применено"), indicator: "green" });
				}
				frm.reload_doc();
			},
			error: (xhr) => {
				const data = xhr && xhr.responseJSON ? xhr.responseJSON : {};
				let message = data._server_messages || data.exception || __("Не удалось применить решение");
				try {
					const parsed = JSON.parse(data._server_messages);
					message = parsed.map((item) => JSON.parse(item).message).join(" ");
				} catch (e) {
					// оставляем исходный текст
				}
				frappe.msgprint({
					title: __("Решение не принято"),
					message: message,
					indicator: "red",
				});
				frm.reload_doc();
			},
		});
	};

	if (decision === "Rejected") {
		frappe.prompt(
			[{ fieldname: "comment", fieldtype: "Small Text", label: __("Причина отклонения (необязательно)") }],
			(values) => send(values.comment),
			__("Отклонить заявку"),
			__("Отклонить")
		);
	} else {
		send(null);
	}
}
