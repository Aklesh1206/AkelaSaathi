"""Lightweight structured HTTP router with Pydantic validation, request IDs, CORS, and latency tracking."""

from __future__ import annotations

import json
import re
import time
import uuid
from dataclasses import dataclass
from typing import Any, Callable
from urllib.parse import parse_qs, urlparse

from pydantic import BaseModel, ValidationError


@dataclass
class ApiResponse:
    status: int
    content_type: str
    body: bytes
    headers: dict[str, str] | None = None


@dataclass
class RequestContext:
    method: str
    path: str
    query: dict[str, list[str]]
    params: dict[str, str]
    raw_body: bytes
    headers: dict[str, str]
    request_id: str

    def json(self) -> dict[str, Any]:
        if not self.raw_body or not self.raw_body.strip():
            return {}
        try:
            data = json.loads(self.raw_body.decode("utf-8"))
        except Exception as exc:
            raise ApiError(400, "invalid_json", f"Malformed JSON payload: {exc}") from exc
        if not isinstance(data, dict):
            raise ApiError(400, "invalid_json", "JSON payload must be an object")
        return data

    def validate(self, model_cls: type[BaseModel]) -> BaseModel:
        data = self.json()
        try:
            return model_cls.model_validate(data)
        except ValidationError as exc:
            raise ApiError(422, "validation_error", "Request validation failed", details=exc.errors()) from exc


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str, details: Any = None) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.details = details


def json_response(status: int, payload: Any, headers: dict[str, str] | None = None) -> ApiResponse:
    return ApiResponse(
        status=status,
        content_type="application/json; charset=utf-8",
        body=json.dumps(payload).encode("utf-8"),
        headers=headers,
    )


def _compile_pattern(path_pattern: str) -> re.Pattern[str]:
    regex = re.sub(r"\{([a-zA-Z_][a-zA-Z0-9_]*)\}", r"(?P<\1>[^/]+)", path_pattern)
    return re.compile(f"^{regex}$")


class ApiRouter:
    def __init__(self, before_dispatch: Callable[[RequestContext], None] | None = None) -> None:
        self._routes: list[tuple[str, str, re.Pattern[str], Callable[[RequestContext], ApiResponse]]] = []
        self._before_dispatch = before_dispatch

    def set_before_dispatch(self, fn: Callable[[RequestContext], None]) -> None:
        self._before_dispatch = fn

    def add(self, method: str, path_pattern: str, handler: Callable[[RequestContext], ApiResponse]) -> None:
        self._routes.append((method.upper(), path_pattern, _compile_pattern(path_pattern), handler))

    def get(self, path_pattern: str) -> Callable:
        def deco(fn: Callable[[RequestContext], ApiResponse]) -> Callable:
            self.add("GET", path_pattern, fn)
            return fn
        return deco

    def post(self, path_pattern: str) -> Callable:
        def deco(fn: Callable[[RequestContext], ApiResponse]) -> Callable:
            self.add("POST", path_pattern, fn)
            return fn
        return deco

    def put(self, path_pattern: str) -> Callable:
        def deco(fn: Callable[[RequestContext], ApiResponse]) -> Callable:
            self.add("PUT", path_pattern, fn)
            return fn
        return deco

    def patch(self, path_pattern: str) -> Callable:
        def deco(fn: Callable[[RequestContext], ApiResponse]) -> Callable:
            self.add("PATCH", path_pattern, fn)
            return fn
        return deco

    def delete(self, path_pattern: str) -> Callable:
        def deco(fn: Callable[[RequestContext], ApiResponse]) -> Callable:
            self.add("DELETE", path_pattern, fn)
            return fn
        return deco

    def route_patterns(self) -> list[tuple[str, str]]:
        return [(m, p) for m, p, _, _ in self._routes]

    def dispatch(
        self,
        method: str,
        raw_path: str,
        raw_body: bytes = b"",
        headers: dict[str, str] | None = None,
    ) -> ApiResponse:
        start = time.perf_counter()
        request_id = f"req_{uuid.uuid4().hex[:10]}"
        parsed = urlparse(raw_path)
        pathname = parsed.path
        query = parse_qs(parsed.query)
        norm_headers = {str(k).lower(): str(v) for k, v in (headers or {}).items()}

        if method.upper() == "OPTIONS":
            return ApiResponse(
                status=204,
                content_type="text/plain",
                body=b"",
                headers={"X-Request-ID": request_id},
            )

        try:
            for route_method, _, regex, handler in self._routes:
                if route_method != method.upper():
                    continue
                m = regex.match(pathname)
                if m:
                    ctx = RequestContext(
                        method=method.upper(),
                        path=pathname,
                        query=query,
                        params=m.groupdict(),
                        raw_body=raw_body,
                        headers=norm_headers,
                        request_id=request_id,
                    )
                    if self._before_dispatch:
                        self._before_dispatch(ctx)
                    resp = handler(ctx)
                    elapsed_ms = round((time.perf_counter() - start) * 1000, 2)
                    hdrs = dict(resp.headers or {})
                    hdrs["X-Request-ID"] = request_id
                    hdrs["X-Process-Time-Ms"] = str(elapsed_ms)
                    return ApiResponse(resp.status, resp.content_type, resp.body, hdrs)

            return json_response(
                404,
                {"error": "Endpoint not found", "code": "not_found", "path": pathname, "requestId": request_id},
                headers={"X-Request-ID": request_id},
            )
        except ApiError as err:
            return json_response(
                err.status,
                {"error": err.message, "code": err.code, "details": err.details, "requestId": request_id},
                headers={"X-Request-ID": request_id},
            )
        except ValueError as err:
            return json_response(
                400,
                {"error": str(err), "code": "bad_request", "requestId": request_id},
                headers={"X-Request-ID": request_id},
            )
        except Exception as exc:
            return json_response(
                500,
                {"error": str(exc), "code": "internal_error", "requestId": request_id},
                headers={"X-Request-ID": request_id},
            )
