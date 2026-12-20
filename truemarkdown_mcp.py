# SPDX-License-Identifier: Apache-2.0
"""Local stdio MCP adapter. Requires only Python 3.10+ and an invited API key."""

from __future__ import annotations

import json
import os
from pathlib import Path
import sys
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import uuid4


DEFAULT_API = "https://truemarkdown.com"
MAX_BYTES = 10 * 1024 ** 2
MAX_MESSAGE_BYTES = 1024 * 1024
MAX_RESPONSE_BYTES = 20 * 1024 ** 2
MAX_ERROR_BYTES = 4096
SUPPORTED = {".txt", ".html", ".htm", ".docx", ".pdf"}
SUPPORTED_MODES = {"fast", "vision"}


class ConversionFailure(RuntimeError):
    pass


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _api_reason(error: HTTPError) -> str:
    """The API's own explanation (detail and code), so the user can act on it."""
    try:
        body = json.loads(error.read(MAX_ERROR_BYTES))
        detail = str(body.get("detail", ""))[:300]
        code = str(body.get("code", ""))[:64]
    except (ValueError, OSError, AttributeError, UnicodeDecodeError):
        return ""
    parts = [part for part in (detail, f"code={code}" if code else "") if part]
    return ": " + " ".join(parts) if parts else ""


def convert_document(path: str, idempotency_key: str | None = None, mode: str = "fast",
                     redline: bool = False, include_comments: bool = False,
                     changes: bool = False) -> dict:
    root = Path(os.environ.get("TRUEMARKDOWN_DOCUMENT_ROOT", ".")).resolve(strict=True)
    source = (root / path).resolve(strict=True)
    if not source.is_relative_to(root) or not source.is_file():
        raise ValueError("Choose a file inside TRUEMARKDOWN_DOCUMENT_ROOT.")
    if source.suffix.lower() not in SUPPORTED:
        raise ValueError("Supported formats: TXT, HTML/HTM, DOCX and PDF.")
    if not isinstance(mode, str) or mode not in SUPPORTED_MODES:
        raise ValueError("mode must be one of: fast, vision.")
    if type(redline) is not bool or type(include_comments) is not bool or type(changes) is not bool:
        raise ValueError("redline, include_comments, and changes must be true or false.")
    with source.open("rb") as stream:
        content = stream.read(MAX_BYTES + 1)
    if len(content) > MAX_BYTES:
        raise ValueError("The testing limit is 10 MiB per file.")
    key = os.environ.get("TRUEMARKDOWN_API_KEY", "").strip()
    if not key:
        raise ValueError("Set TRUEMARKDOWN_API_KEY in the local MCP process environment.")
    base = os.environ.get("TRUEMARKDOWN_API_URL", DEFAULT_API).rstrip("/")
    parsed = urlsplit(base)
    if (parsed.scheme != "https" or not parsed.hostname or parsed.username
            or parsed.password or parsed.path or parsed.query or parsed.fragment):
        raise ValueError("TRUEMARKDOWN_API_URL must be an HTTPS origin without credentials.")
    submission_key = uuid4().hex if idempotency_key is None else idempotency_key
    if (not isinstance(submission_key, str) or not 1 <= len(submission_key) <= 255
            or any(not 33 <= ord(char) <= 126 for char in submission_key)):
        raise ValueError("idempotency_key must contain 1 to 255 visible ASCII characters.")
    boundary = f"truemarkdown-{uuid4().hex}"
    filename = source.name.replace('"', "_").replace("\r", "_").replace("\n", "_")
    body = (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; '
            f'filename="{filename}"\r\nContent-Type: application/octet-stream\r\n\r\n'
            ).encode("utf-8") + content
    if mode != "fast":
        body += (f'\r\n--{boundary}\r\nContent-Disposition: form-data; name="mode"\r\n\r\n'
                 f'{mode}').encode("ascii")
    for flag, enabled in (("redline", redline), ("include_comments", include_comments), ("changes", changes)):
        if enabled:
            body += (f'\r\n--{boundary}\r\nContent-Disposition: form-data; name="{flag}"\r\n\r\n'
                     'true').encode("ascii")
    body += f"\r\n--{boundary}--\r\n".encode("ascii")
    request = Request(
        f"{base}/convert", data=body, method="POST",
        headers={"X-API-Key": key, "Idempotency-Key": submission_key,
                 "Content-Type": f"multipart/form-data; boundary={boundary}"})
    req_timeout = 180 if mode == "vision" else 90
    try:
        with build_opener(_NoRedirect).open(request, timeout=req_timeout) as response:
            data = response.read(MAX_RESPONSE_BYTES + 1)
    except HTTPError as error:
        raise ConversionFailure(
            f"API rejected conversion (HTTP {error.code}){_api_reason(error)}. "
            f"Idempotency key: {submission_key}") from error
    except (URLError, TimeoutError, OSError) as error:
        raise ConversionFailure(
            "Conversion result is uncertain; it may have used pages. Retry the same "
            f"file with idempotency_key={submission_key} within 24 hours, not a fresh key."
        ) from error
    if len(data) > MAX_RESPONSE_BYTES:
        raise ConversionFailure("API result exceeded the local response safety limit.")
    try:
        payload = json.loads(data)
    except (ValueError, UnicodeDecodeError) as error:
        raise ConversionFailure("API returned an invalid response; check usage before retrying.") from error
    if not isinstance(payload, dict) or not isinstance(payload.get("markdown"), str):
        raise ConversionFailure("API returned no Markdown; check usage before retrying.")
    out = {"filename": source.name, "markdown": payload["markdown"],
           "converter_version": payload.get("converter_version"),
           "idempotency_key": submission_key}
    if "mode" in payload:
        out["mode"] = payload["mode"]
    if "credits_charged" in payload:
        out["credits_charged"] = payload["credits_charged"]
    if "page_routing" in payload:
        out["page_routing"] = payload["page_routing"]
    if "revisions" in payload:
        out["revisions"] = payload["revisions"]
    if "changes" in payload:
        out["changes"] = payload["changes"]
    if "review_recommended" in payload:
        out["review_recommended"] = payload["review_recommended"]
    if "review_reasons" in payload:
        out["review_reasons"] = payload["review_reasons"]
    return out


def dispatch(message: dict) -> dict | None:
    identity = message.get("id")
    method = message.get("method")
    if identity is None:
        return None
    if method == "initialize":
        result = {
            "protocolVersion": "2024-11-05",
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "truemarkdown", "version": "0.1.0"},
        }
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": [{
            "name": "convert_document",
            "description": (
                "Convert a local document to Markdown using the Truemarkdown HTTPS API. "
            "Sends document contents to Azure and consumes the account's page credit "
                "allowance on success. Use only files the user authorized for upload. "
            "Supports mode='fast' (1x deterministic) "
            "and mode='vision' (7x vision model on every page, every plan including Free, <=30 PDF pages sync). Paths are confined to TRUEMARKDOWN_DOCUMENT_ROOT. "
            "The result includes converter_version. changes=true also returns changes, review_recommended, "
            "review_reasons, and credits_charged. "
            "For a marked-up contract use mode='fast' and changes=true (7 credits per page on every plan). "
            "Each change has section, kind, before, after, and context. "
            "review_recommended false means the style was readable, not that every edit was captured. "
            "true means do not trust the list. A scanned redline fails and must not be retried on vision. "
            "redline=true (1 credit) keeps ~~deleted~~ / <ins>inserted</ins> and returns DOCX revisions. "
            "include_comments=true adds Word comments. Vision cannot take these flags."),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Path inside the configured document root."},
                "mode": {"type": "string", "enum": ["fast", "vision"], "default": "fast",
                         "description": "Conversion tier: fast (1x), or vision (7x vision model, every plan including Free)."},
                    "idempotency_key": {"type": "string", "description": "Reuse after an uncertain request; valid for 24 hours."},
                    "redline": {"type": "boolean", "default": False,
                                "description": "Keep tracked changes and return revisions (fast mode)."},
                    "include_comments": {"type": "boolean", "default": False,
                                         "description": "Append Word comments (fast mode); may include internal notes."},
                    "changes": {"type": "boolean", "default": False,
                                "description": "Return changes[] with context at 7 credits per page (fast mode, every plan)."},
                },
                "required": ["path"], "additionalProperties": False,
            },
        }]}
    elif method == "tools/call":
        params = message.get("params")
        if not isinstance(params, dict) or params.get("name") != "convert_document":
            return {"jsonrpc": "2.0", "id": identity,
                    "error": {"code": -32602, "message": "Unknown tool."}}
        arguments = params.get("arguments", {})
        try:
            if (not isinstance(arguments, dict)
                    or not isinstance(arguments.get("path"), str)
                or set(arguments) - {"path", "idempotency_key", "mode", "redline", "include_comments", "changes"}):
                raise ValueError("A document path is required.")
            converted = convert_document(**arguments)
            result = {"content": [{"type": "text", "text": json.dumps(converted)}]}
        except (ValueError, OSError, ConversionFailure) as error:
            result = {"isError": True, "content": [{"type": "text", "text": str(error)}]}
    else:
        return {"jsonrpc": "2.0", "id": identity,
                "error": {"code": -32601, "message": "Method not found."}}
    return {"jsonrpc": "2.0", "id": identity, "result": result}


def main() -> None:
    while True:
        line = sys.stdin.buffer.readline(MAX_MESSAGE_BYTES + 1)
        if not line:
            break
        if len(line) > MAX_MESSAGE_BYTES:
            print("MCP input exceeded the local message limit.", file=sys.stderr)
            raise SystemExit(2)
        try:
            message = json.loads(line)
            if (not isinstance(message, dict) or message.get("jsonrpc") != "2.0"
                    or not isinstance(message.get("method"), str)):
                raise ValueError("Invalid JSON-RPC request.")
            response = dispatch(message)
        except (ValueError, UnicodeDecodeError):
            response = {"jsonrpc": "2.0", "id": None,
                        "error": {"code": -32700, "message": "Invalid JSON-RPC request."}}
        if response is not None:
            print(json.dumps(response), flush=True)


if __name__ == "__main__":
    main()
