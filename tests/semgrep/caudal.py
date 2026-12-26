# Fixtures for .semgrep/caudal.yml (run: semgrep --test --config .semgrep tests/semgrep).
# Annotated lines are required findings or required non-findings (semgrep test syntax).
# This file is only ever parsed by semgrep, never imported.
import logging

from sqlalchemy import text

log = logging.getLogger("x")
logger = log


def sql_cases(conn, session, table, user_id, rows):
    # ruleid: caudal.no-sql-format
    conn.execute(text(f"SELECT * FROM t WHERE id = {user_id}"))
    # ruleid: caudal.no-sql-format
    conn.execute(text("SELECT * FROM t WHERE id = " + user_id))
    # ruleid: caudal.no-sql-format
    conn.execute(text("SELECT * FROM t WHERE id = %s" % user_id))
    # ruleid: caudal.no-sql-format
    conn.execute(text("SELECT * FROM {}".format(table)))
    # ruleid: caudal.no-sql-format
    session.execute(f"DELETE FROM t WHERE id = {user_id}")
    # ruleid: caudal.no-sql-format
    conn.exec_driver_sql("DELETE FROM t WHERE id = " + user_id)
    # ruleid: caudal.no-sql-format
    query = f"SELECT * FROM {table}"
    conn.execute(query)
    # ok: caudal.no-sql-format
    conn.execute(text("SELECT * FROM t WHERE id = :id"), {"id": user_id})
    # ok: caudal.no-sql-format
    conn.execute(text("PRAGMA foreign_keys=ON"))
    # ok: caudal.no-sql-format
    conn.executemany(text("INSERT INTO t(a) VALUES (:a)"), rows)
    # ok: caudal.no-sql-format
    log.info(f"not sql {user_id}")


def log_cases(amount, isin, row, fund_name, count, ms):
    # ruleid: caudal.no-sensitive-log
    log.info("loaded %s", amount)
    # ruleid: caudal.no-sensitive-log
    logger.warning("bad isin", isin)
    # ruleid: caudal.no-sensitive-log
    log.error("x", extra={"a": 1}, description=row.description)
    # ruleid: caudal.no-sensitive-log
    log.debug(f"fund {fund_name} imported")
    # ruleid: caudal.no-sensitive-log, caudal.no-sensitive-log-flow
    log_event(log, 20, "IMPORT", file_name=row.file_name)
    # ruleid: caudal.no-sensitive-log, caudal.no-sensitive-log-flow
    log_event(log, 20, "IMPORT", rows=row.header)
    # ruleid: caudal.no-sensitive-log, caudal.no-sensitive-log-flow
    log.info("lot", lot.units)
    # ruleid: caudal.no-sensitive-log, caudal.no-sensitive-log-flow
    log_event(log, 20, "ACCOUNT", hint=account.iban)
    # ruleid: caudal.no-sensitive-log
    log.warning("provider", api_key)
    # ok: caudal.no-sensitive-log
    log.info("IMPORT_DONE", extra={"rows": count})
    # ok: caudal.no-sensitive-log
    log_event(log, 20, "IMPORT_DONE", rows=count, ms=ms)
    # ok: caudal.no-sensitive-log
    log_event(log, 20, "X", error_type=type(row).__name__)
    # ok: caudal.no-sensitive-log
    print(amount)


def log_cases_4b(mv, category_id, rule_ids, row):
    # ruleid: caudal.no-sensitive-log, caudal.no-sensitive-log-flow
    log_event(log, 20, "category_rule.create", target=mv.counterparty)
    # ruleid: caudal.no-sensitive-log
    log_event(log, 20, "category.create", label=row["category"])
    # ruleid: caudal.no-sensitive-log, caudal.no-sensitive-log-flow
    log.info("rule", mv.description)
    # ok: caudal.no-sensitive-log
    log_event(log, 20, "category.create", category_id=category_id)
    # ok: caudal.no-sensitive-log
    log_event(log, 20, "category_rule.delete", rule_ids=rule_ids, n=3)
    # ok: caudal.no-sensitive-log
    log.info("category.bulk_apply")


def log_flow_cases(mv, row, rule):
    target = mv.counterparty
    # ruleid: caudal.no-sensitive-log-flow
    log_event(log, 20, "category_rule.create", target=target)
    # ruleid: caudal.no-sensitive-log-flow
    log.info("x %s", str(mv.description))
    text = row["value"].strip()
    # ruleid: caudal.no-sensitive-log-flow
    log_event(log, 20, "x", hint=text)
    # ok: caudal.no-sensitive-log-flow
    log_event(log, 20, "x", n=len(mv.description))
    new_id = rule.id
    # ok: caudal.no-sensitive-log-flow
    log_event(log, 20, "category_rule.create", rule_id=new_id)
    owner = mv.account_id
    # ok: caudal.no-sensitive-log-flow
    log_event(log, 20, "x", account=owner)


# ruleid: caudal.http-only-in-prices
import httpx
# ruleid: caudal.http-only-in-prices
from urllib.request import urlopen
# ruleid: caudal.http-only-in-prices
import socket
# ruleid: caudal.http-only-in-prices
from urllib import request
# ruleid: caudal.http-only-in-prices
from http import client
# ruleid: caudal.no-dynamic-provider
import importlib
# ruleid: caudal.no-dynamic-provider
from importlib.metadata import entry_points
# ok: caudal.http-only-in-prices
from app.prices.http import GuardedHttpClient


def provider_cases(name, key, dist):
    # ruleid: caudal.no-dynamic-provider
    mod = __import__(name)
    # ruleid: caudal.no-dynamic-provider
    eps = dist.entry_points(group="caudal.providers")
    # ok: caudal.no-dynamic-provider
    providers = (GuardedHttpClient,)
    return mod, eps, providers


async def connection_cases(loop):
    # ruleid: caudal.http-only-in-prices
    return await loop.create_connection(object, "example.test", 443)


def secret_cases(key, exc_type):
    # ruleid: caudal.no-secret-log
    log.debug("key %s", key.reveal())
    # ruleid: caudal.no-secret-log
    message = f"bad key {key.reveal()}"
    # ruleid: caudal.no-secret-log
    raise ValueError("bad", key.reveal())
    # ok: caudal.no-secret-log
    headers = {"Authorization": key.reveal()}
    return message, headers


def path_cases(name, upload, base, token, data_dir):
    # ruleid: caudal.no-user-path
    open(name, "rb")
    # ruleid: caudal.no-user-path
    os.open(upload, os.O_RDONLY)
    # ruleid: caudal.no-user-path
    Path(name)
    # ruleid: caudal.no-user-path
    Path(base, upload)
    # ruleid: caudal.no-user-path
    os.path.join(base, upload)
    # ok: caudal.no-user-path
    open("/etc/hostname")
    # ok: caudal.no-user-path
    Path("/data") / "x"
    # ok: caudal.no-user-path
    os.path.join("a", "b")
    # ok: caudal.no-user-path
    Path(__file__).resolve()
    # ok: caudal.no-user-path
    open(os.path.join("a", "b"))
    # ok: caudal.no-user-path
    open(token)  # nosemgrep: caudal.no-user-path


class Holder:
    def method(self):
        # ok: caudal.no-user-path
        return Path(self)


def supervisor_cases(client, os, url, SERVICES_MQTT_URL):
    # ruleid: caudal.supervisor-only-literal
    token = os.environ.get("SUPERVISOR_TOKEN")
    # ruleid: caudal.supervisor-only-literal
    core = "http://supervisor/core/api/states"
    # ruleid: caudal.supervisor-only-literal
    other = "http://supervisor/addons"
    # ok: caudal.supervisor-only-literal
    fine = "https://example.test/supervisor"
    # ruleid: caudal.supervisor-literal-url
    client.stream("GET", url)
    # ruleid: caudal.supervisor-literal-url
    client.stream("POST", SERVICES_MQTT_URL)
    # ruleid: caudal.supervisor-literal-url
    client.post(SERVICES_MQTT_URL)
    # ruleid: caudal.supervisor-literal-url
    client.get(url)
    # ok: caudal.supervisor-literal-url
    client.stream("GET", SERVICES_MQTT_URL, headers={})
    # ok: caudal.supervisor-literal-url
    client.get(SERVICES_MQTT_URL)
    return None


# THREAT_MODEL WEB-E2: routes only through @route(method, path, access).
def route_cases(router, app, handler, route):
    # ruleid: caudal.require-level
    @router.get("/x")
    async def undeclared(request): ...

    # ruleid: caudal.require-level
    @app.api_route("/x")
    def undeclared_sync(request): ...

    # ruleid: caudal.require-level
    router.add_api_route("/x", handler)

    # ok: caudal.require-level
    @route("GET", "/x", None)
    async def declared(request): ...

    # ruleid: caudal.require-level
    app.mount("/static", handler)

    # ruleid: caudal.require-level
    @app.route("/x")
    async def starlette_route(request): ...

    # ruleid: caudal.require-level
    @router.websocket("/ws")
    async def socket(websocket): ...

    # ruleid: caudal.require-level
    router.add_websocket_route("/ws", handler)

    # ruleid: caudal.require-level
    @router.head("/x")
    async def head_only(request): ...


# THREAT_MODEL ING-S1, ING-S2: identity headers only in app/api/edge.py, after the peer check.
def identity_header_cases(request, scope, header, state):
    # ruleid: caudal.identity-headers-only-at-edge
    request.headers.get("x-remote-user-id")
    # ruleid: caudal.identity-headers-only-at-edge
    request.headers["X-Remote-User-Name"]
    # ruleid: caudal.identity-headers-only-at-edge
    request.headers.getlist("x-ingress-path")
    # ruleid: caudal.identity-headers-only-at-edge
    header(scope, b"x-remote-user-display-name")
    # ok: caudal.identity-headers-only-at-edge
    request.headers.get("x-csrf-token")
    # ok: caudal.identity-headers-only-at-edge
    return getattr(state, "ha_user_id", None)
