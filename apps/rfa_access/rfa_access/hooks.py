app_name = "rfa_access"
app_title = "Access Request"
app_publisher = "Access Request contributors"
app_description = "Access request workflow for the stand"
app_email = "admin@example.local"
app_license = "mit"

# Apps
# ------------------

# required_apps = []

# Each item in the list will be shown as an app in the apps page
# add_to_apps_screen = [
# 	{
# 		"name": "rfa_access",
# 		"logo": "/assets/rfa_access/logo.png",
# 		"title": "Access Request",
# 		"route": "/rfa_access",
# 		"has_permission": "rfa_access.api.permission.has_app_permission",
# 	}
# ]

# The dock, the rail down the left of the desk, is a document rather than a hook. Author it in
# Manage Dock on a developer-mode site and press Export to App, and it is written to
# `rfa_access/dock/rfa_access/rfa_access.json` for git to carry. An app that ships none has no
# rail: its sidebar gets a switcher in the header instead.
#
# A companion app, one that extends a host app rather than standing on its own, says so with
# `mount_on` on that same record, and its entries are appended to the host's rail. Mounting keeps
# the companion off the apps screen, so it takes precedence over any add_to_apps_screen above.

# Includes in <head>
# ------------------

# include js, css files in header of desk.html
# app_include_css = "/assets/rfa_access/css/rfa_access.css"
# app_include_js = "/assets/rfa_access/js/rfa_access.js"

# include js, css files in header of web template
# web_include_css = "/assets/rfa_access/css/rfa_access.css"
# web_include_js = "/assets/rfa_access/js/rfa_access.js"

# include custom scss in every website theme (without file extension ".scss")
# website_theme_scss = "rfa_access/public/scss/website"

# include js, css files in header of web form
# webform_include_js = {"doctype": "public/js/doctype.js"}
# webform_include_css = {"doctype": "public/css/doctype.css"}

# include js in page
# page_js = {"page" : "public/js/file.js"}

# include js in doctype views
# doctype_js = {"doctype" : "public/js/doctype.js"}
# doctype_list_js = {"doctype" : "public/js/doctype_list.js"}
# doctype_kanban_js = {"doctype" : "public/js/doctype_kanban.js"}
# doctype_tree_js = {"doctype" : "public/js/doctype_tree.js"}
# doctype_calendar_js = {"doctype" : "public/js/doctype_calendar.js"}

# Svg Icons
# ------------------
# include app icons in desk
# app_include_icons = "rfa_access/public/icons.svg"

# Home Pages
# ----------

# application home page (will override Website Settings)
# home_page = "login"

# website user home page (by Role)
# role_home_page = {
# 	"Role": "home_page"
# }

# Generators
# ----------

# automatically create page for each record of this doctype
# website_generators = ["Web Page"]

# automatically load and sync documents of this doctype from downstream apps
# importable_doctypes = [doctype_1]

# Jinja
# ----------

# add methods and filters to jinja environment
# jinja = {
# 	"methods": "rfa_access.utils.jinja_methods",
# 	"filters": "rfa_access.utils.jinja_filters"
# }

# Installation
# ------------

# before_install = "rfa_access.install.before_install"
# after_install = "rfa_access.install.after_install"

# Uninstallation
# ------------

# before_uninstall = "rfa_access.uninstall.before_uninstall"
# after_uninstall = "rfa_access.uninstall.after_uninstall"

# Integration Setup
# ------------------
# To set up dependencies/integrations with other apps
# Name of the app being installed is passed as an argument

# before_app_install = "rfa_access.utils.before_app_install"
# after_app_install = "rfa_access.utils.after_app_install"

# Integration Cleanup
# -------------------
# To clean up dependencies/integrations with other apps
# Name of the app being uninstalled is passed as an argument

# before_app_uninstall = "rfa_access.utils.before_app_uninstall"
# after_app_uninstall = "rfa_access.utils.after_app_uninstall"

# Build
# ------------------
# To hook into the build process

# after_build = "rfa_access.build.after_build"

# To hook into the build process of other apps
# The list of apps being built is passed as an argument

# after_app_build = "rfa_access.build.after_app_build"

# Desk Notifications
# ------------------
# See frappe.core.notifications.get_notification_config

# notification_config = "rfa_access.notifications.get_notification_config"

# Awesome Bar
# -----------
# Extra search results: list of dicts with label, description, route, index.
# awesomebar_search = ["rfa_access.search.awesomebar_results"]

# Permissions
# -----------
# Permissions evaluated in scripted ways

# permission_query_conditions = {
# 	"Event": "frappe.desk.doctype.event.event.get_permission_query_conditions",
# }
#
# has_permission = {
# 	"Event": "frappe.desk.doctype.event.event.has_permission",
# }

# Document Events
# ---------------
# Hook on document methods and events

# doc_events = {
# 	"*": {
# 		"on_update": "method",
# 		"on_cancel": "method",
# 		"on_trash": "method"
# 	}
# }

# Scheduled Tasks
# ---------------

# scheduler_events = {
# 	"all": [
# 		"rfa_access.tasks.all"
# 	],
# 	"daily": [
# 		"rfa_access.tasks.daily"
# 	],
# 	"hourly": [
# 		"rfa_access.tasks.hourly"
# 	],
# 	"weekly": [
# 		"rfa_access.tasks.weekly"
# 	],
# 	"monthly": [
# 		"rfa_access.tasks.monthly"
# 	],
# }

# Testing
# -------

# before_tests = "rfa_access.install.before_tests"

# Extend DocType Class
# ------------------------------
#
# Specify custom mixins to extend the standard doctype controller.
# extend_doctype_class = {
# 	"Task": "rfa_access.custom.task.CustomTaskMixin"
# }

# Overriding Methods
# ------------------------------
#
# override_whitelisted_methods = {
# 	"frappe.desk.doctype.event.event.get_events": "rfa_access.event.get_events"
# }
#
# each overriding function accepts a `data` argument;
# generated from the base implementation of the doctype dashboard,
# along with any modifications made in other Frappe apps
# override_doctype_dashboards = {
# 	"Task": "rfa_access.task.get_dashboard_data"
# }

# exempt linked doctypes from being automatically cancelled
#
# auto_cancel_exempted_doctypes = ["Auto Repeat"]

# Ignore links to specified DocTypes when deleting documents
# -----------------------------------------------------------

# ignore_links_on_delete = ["Communication"]

# Request Events
# ----------------
# before_request = ["rfa_access.utils.before_request"]
# after_request = ["rfa_access.utils.after_request"]

# Job Events
# ----------
# before_job = ["rfa_access.utils.before_job"]
# after_job = ["rfa_access.utils.after_job"]

# User Data Protection
# --------------------

# user_data_fields = [
# 	{
# 		"doctype": "{doctype_1}",
# 		"filter_by": "{filter_by}",
# 		"redact_fields": ["{field_1}", "{field_2}"],
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_2}",
# 		"filter_by": "{filter_by}",
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_3}",
# 		"strict": False,
# 	},
# 	{
# 		"doctype": "{doctype_4}"
# 	}
# ]

# Authentication and authorization
# --------------------------------

# auth_hooks = [
# 	"rfa_access.auth.validate"
# ]

# on_social_login = "rfa_access.auth.on_social_login"

# Access Request: права и установка
# ----------------------------------
doctype_js = {
	"Access Request": "public/js/viewer_readonly.js",
	"Project": "public/js/viewer_readonly.js",
	"Task": "public/js/viewer_readonly.js",
}

doc_events = {
	"Comment": {
		"before_insert": "rfa_access.access_request.permissions.guard_viewer_comment",
		"validate": "rfa_access.access_request.permissions.guard_viewer_comment",
		"on_trash": "rfa_access.access_request.permissions.guard_viewer_comment",
	}
}

override_whitelisted_methods = {
	"frappe.desk.desktop.get_desktop_page": "rfa_access.setup.desk.get_desktop_page",
	"frappe.desk.form.utils.add_comment": "rfa_access.access_request.permissions.add_comment",
}

permission_query_conditions = {
	"Access Request": "rfa_access.access_request.permissions.get_permission_query_conditions",
}
has_permission = {
	"Access Request": "rfa_access.access_request.permissions.has_permission",
}

before_install = ["rfa_access.setup.install.before_install"]
before_migrate = ["rfa_access.setup.install.before_migrate"]
after_install = ["rfa_access.setup.install.after_install"]
after_migrate = ["rfa_access.setup.install.after_migrate"]

# Automatically update python controller files with type annotations for this app.
# export_python_type_annotations = True

# default_log_clearing_doctypes = {
# 	"Logging DocType Name": 30  # days to retain logs
# }

# Translation
# ------------
# List of apps whose translatable strings should be excluded from this app's translations.
# ignore_translatable_strings_from = []
