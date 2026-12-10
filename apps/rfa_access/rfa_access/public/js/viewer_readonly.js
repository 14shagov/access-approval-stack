// Скрывает поле ввода комментария, не затрагивая историю и сообщения Activity.
// Сервер дополнительно запрещает запись Comment в doc_events.

function rfaHideCommentForViewer(frm) {
	const roles = frappe.user_roles || [];
	if (roles.includes("Administrator") || roles.includes("System Manager")) {
		return;
	}
	if (roles.includes("Access Requester") || roles.includes("Access Approver")) {
		return;
	}
	if (roles.includes("Access Viewer")) {
		frm.timeline?.wrapper?.find(".comment-box").hide();
	}
}

frappe.ui.form.on("Access Request", {
	refresh: rfaHideCommentForViewer,
});

frappe.ui.form.on("Project", {
	refresh: rfaHideCommentForViewer,
});

frappe.ui.form.on("Task", {
	refresh: rfaHideCommentForViewer,
});
