FROM python:3.12-slim AS stage
WORKDIR /stage
COPY setup/load_dataset.py setup/
COPY src/HolidayRush/Loader.cls src/HolidayRush/
COPY cloud/stage.py .
RUN python stage.py /out

FROM containers.intersystems.com/intersystems/supplychainorchestrator-community:2026.1-1.7.3
COPY --from=stage --chown=51773:51773 /out/csv /tmp/hr-load-demo/
COPY --from=stage --chown=51773:51773 /out/install.script /opt/desk/
COPY --chown=51773:51773 src /opt/desk/src/
COPY --chown=51773:51773 cloud/Desk.cls dataset/humidity_LOC-WARE-001.csv /opt/desk/
COPY --chown=51773:51773 cloud/index.html /usr/irissys/csp/holidayrush/
COPY --chown=51773:51773 cloud/httpd-local.conf /usr/irissys/httpd/conf/httpd-local.conf
RUN iris start IRIS quietly \
 && iris session IRIS -U SC < /opt/desk/install.script > /tmp/desk-install.log \
 && cat /tmp/desk-install.log \
 && grep -Fxq 'HR_DESK_READY' /tmp/desk-install.log \
 && iris stop IRIS quietly
