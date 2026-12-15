"""Odoo 17 external API client over JSON-RPC (/jsonrpc, execute_kw).

The password or API key is passed in from the environment and is never logged.
Errors are raised as OdooError with the server's message but without arguments,
so record values and credentials do not leak into logs.
"""

from __future__ import annotations

import itertools
from typing import Any, Protocol

import requests


class OdooError(RuntimeError):
    """The Odoo server rejected a call (access right, validation, missing record).

    kind is Odoo's exception class name, e.g. "odoo.exceptions.AccessError", so a
    caller can tell a permission refusal apart from a validation error.
    """

    def __init__(self, message: str, kind: str = "") -> None:
        super().__init__(message)
        self.kind = kind

    @property
    def is_access_denied(self) -> bool:
        return self.kind.endswith(("AccessError", "AccessDenied"))


class OdooLike(Protocol):
    def execute(self, model: str, method: str, *args: Any, **kwargs: Any) -> Any: ...


class JsonRpcOdoo:
    """Minimal client: login once, then execute_kw for every call."""

    def __init__(self, url: str, db: str, user: str, password: str,
                 timeout: float = 60.0) -> None:
        self.url = url.rstrip("/") + "/jsonrpc"
        self.db = db
        self._password = password
        self.timeout = timeout
        self._ids = itertools.count(1)
        self.uid = self._call("common", "login", db, user, password)
        if not self.uid:
            raise OdooError("Odoo login failed: check ODOO_DB, ODOO_USER and ODOO_PASSWORD",
                            kind="odoo.exceptions.AccessDenied")

    def _call(self, service: str, method: str, *args: Any) -> Any:
        payload = {"jsonrpc": "2.0", "method": "call", "id": next(self._ids),
                   "params": {"service": service, "method": method, "args": list(args)}}
        try:
            resp = requests.post(self.url, json=payload, timeout=self.timeout)
            resp.raise_for_status()
        except requests.RequestException as exc:
            raise OdooError(f"Odoo not reachable at {self.url}: {type(exc).__name__}") from exc
        body = resp.json()
        if body.get("error"):
            data = body["error"].get("data", {})
            raise OdooError(data.get("message") or body["error"].get("message", "Odoo error"),
                            kind=data.get("name", ""))
        return body.get("result")

    def execute(self, model: str, method: str, *args: Any, **kwargs: Any) -> Any:
        return self._call("object", "execute_kw", self.db, self.uid, self._password,
                          model, method, list(args), kwargs)
