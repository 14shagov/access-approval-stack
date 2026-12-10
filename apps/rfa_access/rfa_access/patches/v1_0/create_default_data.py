from rfa_access.setup.install import create_default_data


def execute() -> None:
	"""Создаёт компанию, роли, тестовых пользователей и настройки (идемпотентно)."""
	create_default_data()
