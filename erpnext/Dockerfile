# syntax=docker/dockerfile:1
# Собственный образ ERPNext: официальный образ frappe_docker нужной версии
# плюс приложение rfa_access из каталога apps/ этого репозитория.
#
# Почему не официальные Containerfile из frappe_docker: их сборка (layered/custom/production)
# получает приложения через apps.json и bench get-app по git-URL, а эта сборка ничего не знает
# о локальных каталогах. Наше приложение живёт в этом же репозитории и в отдельном git-репозитории
# не публикуется, поэтому берём официальный образ за основу и ставим приложение штатной
# командой bench get-app из локального пути.

ARG RFA_BASE_IMAGE=frappe/erpnext:v16.60.0
FROM ${RFA_BASE_IMAGE}

USER frappe
WORKDIR /home/frappe/frappe-bench

# Исходники приложения (без .git и __pycache__, они исключены через .dockerignore).
COPY --chown=frappe:0 apps/rfa_access /tmp/rfa_access-src

# bench get-app умеет локальный путь, но ожидает git-репозиторий:
# создаём временный репозиторий только внутри образа и ставим приложение в bench.
# --skip-assets: скрипты форм и списка загружаются из приложения, без сборки отдельного bundle.
RUN git init -q /tmp/rfa_access-src \
	&& git -C /tmp/rfa_access-src add -A \
	&& git -C /tmp/rfa_access-src \
		-c user.email=build@example.local -c user.name=build \
		commit -qm "build: rfa_access" \
	&& bench get-app --skip-assets file:///tmp/rfa_access-src \
	&& rm -rf /tmp/rfa_access-src

# JSON-определения флоу Activepieces: bootstrap импортирует их по этому пути.
COPY --chown=frappe:0 flows /opt/rfa/flows
COPY --chown=frappe:0 scripts/ap_setup.py /opt/rfa/ap_setup.py

# Проверка на этапе сборки: приложение импортируется в окружении bench.
RUN ./env/bin/python -c "import rfa_access; print('rfa_access', rfa_access.__version__)"

LABEL org.opencontainers.image.title="rfa/erpnext" \
	org.opencontainers.image.description="ERPNext с приложением rfa_access" \
	org.opencontainers.image.base.name="${RFA_BASE_IMAGE}"
