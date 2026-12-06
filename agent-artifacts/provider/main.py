import base64
import csv
import gzip
import io
import json
import mimetypes
import signal
import sys
import uuid
from datetime import date
from typing import Any
from urllib.parse import quote, unquote, urlsplit

import httpx

_MAX_REQUEST_BYTES = 2 * 1024 * 1024
_MAX_RESPONSE_BYTES = 5 * 1024 * 1024
# Base64 and JSON overhead must still fit in the 5 MiB response.
_MAX_FILE_BYTES = 3584 * 1024
_ARTIFACTS_PERMISSION = "artifacts"
_DEFAULT_SUFFIXES = (".md", ".html", ".pdf", ".docx", ".xlsx", ".csv")
_MAX_SUFFIXES = 50
_MAX_SUMMARY_SESSIONS = 20
_MAX_MESSAGE_CHARS = 2000
_STATUS_ERROR_CODES = {
    400: "bad_request",
    401: "authorization_required",
    403: "action_forbidden",
    422: "bad_request",
}

_DATE_PROPERTIES = {
    "start_date": {
        "type": "string",
        "pattern": "^\\d{4}-\\d{2}-\\d{2}$",
        "description": "按产物更新时间筛选的开始日期（含），格式 YYYY-MM-DD，北京时间。不传表示不限开始时间。",
    },
    "end_date": {
        "type": "string",
        "pattern": "^\\d{4}-\\d{2}-\\d{2}$",
        "description": "按产物更新时间筛选的结束日期（含），格式 YYYY-MM-DD，北京时间。不传表示不限结束时间。",
    },
}
_SUFFIXES_PROPERTY = {
    "suffixes": {
        "type": "array",
        "items": {"type": "string", "minLength": 1, "maxLength": 20},
        "minItems": 1,
        "maxItems": _MAX_SUFFIXES,
        "uniqueItems": True,
        "description": (
            "文件后缀筛选，例如 [\".pptx\", \".md\"]。不传时使用管理后台默认的 "
            f"{'、'.join(_DEFAULT_SUFFIXES)}。"
        ),
    }
}
_USER_ID_PROPERTY = {
    "user_id": {
        "type": "string",
        "minLength": 1,
        "maxLength": 64,
        "description": "只看该用户的产物，使用 list_artifact_users 返回的 user_id。",
    }
}
_PAGE_PROPERTIES = {
    "limit": {
        "type": "integer",
        "minimum": 1,
        "maximum": 100,
        "description": "每页条数，默认 20。",
    },
    "offset": {
        "type": "integer",
        "minimum": 0,
        "description": "跳过的条数，默认 0。",
    },
}
_SESSION_ID_PROPERTY = {
    "session_id": {
        "type": "string",
        "format": "uuid",
        "description": "会话 ID，来自产物列表或导出数据中的会话 ID。",
    }
}


def _tool_spec(
    key: str, description: str, properties: dict, required: list[str]
) -> dict[str, Any]:
    return {
        "key": key,
        "upstream_name": key,
        "description": description,
        "input_schema": {
            "type": "object",
            "properties": properties,
            "required": required,
            "additionalProperties": False,
        },
        "output_schema": None,
        "effect": "read",
        "retry_policy": "safe",
        "confirmation": "not_required",
        "source_revision": f"{key}-v1",
    }


_TOOL_SPECS = [
    _tool_spec(
        "get_artifact_statistics",
        "获取产物统计：活跃用户数、总产物数和人均产物数，可按更新时间和文件后缀筛选。",
        {**_DATE_PROPERTIES, **_SUFFIXES_PROPERTY},
        [],
    ),
    _tool_spec(
        "list_artifact_suffixes",
        "列出筛选范围内实际出现过的全部文件后缀，用作后缀筛选的可选项。",
        {**_USER_ID_PROPERTY, **_DATE_PROPERTIES},
        [],
    ),
    _tool_spec(
        "list_artifact_users",
        (
            "分页列出有产物的用户及其产物数、会话数和最近产出时间，按产物数从多到少排序。"
            "可按关键词查找用户，用于把姓名换成 user_id。"
        ),
        {
            "q": {
                "type": "string",
                "minLength": 1,
                "maxLength": 200,
                "description": "关键词，模糊匹配用户 ID、用户名和姓名。",
            },
            **_SUFFIXES_PROPERTY,
            **_DATE_PROPERTIES,
            **_PAGE_PROPERTIES,
        },
        [],
    ),
    _tool_spec(
        "list_artifacts",
        (
            "分页列出产物：文件名、工作区路径、所属用户、所属会话 ID 与标题、出现次数和更新时间，"
            "按更新时间倒序排列。同一用户的同名文件只返回最新一条。"
        ),
        {
            **_USER_ID_PROPERTY,
            "q": {
                "type": "string",
                "minLength": 1,
                "maxLength": 200,
                "description": "关键词，模糊匹配文件路径、文件名和会话标题。",
            },
            **_SUFFIXES_PROPERTY,
            **_DATE_PROPERTIES,
            **_PAGE_PROPERTIES,
        },
        [],
    ),
    _tool_spec(
        "export_artifacts",
        (
            "导出筛选范围内的全部产物明细，以 gzip 压缩的 CSV 文件保存到工作区。列包括用户名、姓名、"
            "用户 ID、产物名称、工作区路径、出现次数、对话 ID、对话标题、创建时间和更新时间"
            "（北京时间）。用于个人或多人的产物分析。"
        ),
        {
            **_USER_ID_PROPERTY,
            "q": {
                "type": "string",
                "minLength": 1,
                "maxLength": 200,
                "description": "关键词，模糊匹配文件路径、文件名和会话标题。",
            },
            **_SUFFIXES_PROPERTY,
            **_DATE_PROPERTIES,
        },
        [],
    ),
    _tool_spec(
        "get_artifact_file",
        "取回某个产物的文件原文并保存到工作区，用于查看产物的具体内容。",
        {
            **_SESSION_ID_PROPERTY,
            "workspace_path": {
                "type": "string",
                "minLength": 1,
                "maxLength": 1024,
                "description": "产物的工作区路径，来自产物列表或导出数据。",
            },
        },
        ["session_id", "workspace_path"],
    ),
    _tool_spec(
        "get_conversation_summaries",
        (
            "批量获取会话的基本信息和 AI 摘要（概述、要点、产出、待办），用于了解产物是在什么"
            "对话中、为了做什么而产生的。"
        ),
        {
            "session_ids": {
                "type": "array",
                "items": {"type": "string", "format": "uuid"},
                "minItems": 1,
                "maxItems": _MAX_SUMMARY_SESSIONS,
                "uniqueItems": True,
                "description": f"会话 ID 列表，一次最多 {_MAX_SUMMARY_SESSIONS} 个。",
            }
        },
        ["session_ids"],
    ),
    _tool_spec(
        "get_conversation_messages",
        (
            "获取单个会话的精简对话记录：用户提问、附件名、AI 回复正文和调用的工具名，"
            f"每条正文最多 {_MAX_MESSAGE_CHARS} 字。默认返回最新的消息，按时间正序排列。"
        ),
        {
            **_SESSION_ID_PROPERTY,
            "limit": {
                "type": "integer",
                "minimum": 1,
                "maximum": 200,
                "description": "读取的原始消息条数，默认 100。工具调用结果也计入条数，但不返回。",
            },
            "before_id": {
                "type": "integer",
                "minimum": 1,
                "description": "只读取该消息 ID 之前的消息，传入上次返回的 next_before_id 可继续向前翻页。",
            },
        },
        ["session_id"],
    ),
]
_TOOLS = {spec["key"]: spec for spec in _TOOL_SPECS}


class ProgramError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _api_base_url(context: dict[str, Any]) -> str:
    configuration = context.get("configuration")
    public = configuration.get("public") if isinstance(configuration, dict) else None
    value = public.get("api_base_url") if isinstance(public, dict) else None
    if not isinstance(value, str) or not value.strip():
        raise ProgramError("bad_request", "管理员需要配置平台 API 地址")
    url = value.strip().rstrip("/")
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"} or not parts.netloc:
        raise ProgramError("bad_request", "平台 API 地址必须是 http(s) URL")
    return url


def _credentials(values: Any) -> tuple[str, str]:
    username = values.get("username") if isinstance(values, dict) else None
    password = values.get("password") if isinstance(values, dict) else None
    if not all(isinstance(item, str) and item.strip() for item in (username, password)):
        raise ProgramError("authorization_required", "请填写管理员账号和密码")
    return username.strip(), password


def _raise_for_error(response: httpx.Response, action: str) -> None:
    status = response.status_code
    try:
        message = response.json().get("message")
    except ValueError:
        message = f"平台返回了非 JSON 响应（HTTP {status}）"
    code = _STATUS_ERROR_CODES.get(
        status, "unavailable" if status >= 500 else "external_error"
    )
    raise ProgramError(code, f"{action}失败：{message}")


def _data(response: httpx.Response, action: str) -> Any:
    if response.is_error:
        _raise_for_error(response, action)
    try:
        payload = response.json()
    except ValueError as exc:
        raise ProgramError(
            "external_error",
            f"{action}失败：平台返回了非 JSON 响应（HTTP {response.status_code}）",
        ) from exc
    if payload.get("code") != 0:
        raise ProgramError("external_error", f"{action}失败：{payload.get('message')}")
    return payload.get("data")


def _client(context: dict[str, Any]) -> httpx.Client:
    return httpx.Client(base_url=_api_base_url(context), timeout=60.0)


def _login_admin(client: httpx.Client, username: str, password: str) -> dict:
    """Log in, bind the token to the client and require the artifacts permission."""
    response = client.post(
        "/auth/login", json={"username": username, "password": password}
    )
    if response.status_code in {400, 401}:
        raise ProgramError(
            "authorization_required",
            f"登录失败：{response.json().get('message')}，请重新授权",
        )
    token = _data(response, "登录")["access_token"]
    client.headers["Authorization"] = f"Bearer {token}"
    me = _data(client.get("/auth/me"), "读取账号信息")
    if _ARTIFACTS_PERMISSION not in me["admin_permissions"]:
        raise ProgramError(
            "action_forbidden", "该账号没有管理后台「产物管理」权限，无法读取产物数据"
        )
    return me


def configuration_validate(context: dict[str, Any]) -> dict[str, Any]:
    _api_base_url(context)
    return {}


def authorization_identity(context: dict[str, Any]) -> dict[str, Any]:
    return {"identity": {"api_base_url": _api_base_url(context)}}


def authorization_begin(_context: dict[str, Any]) -> dict[str, Any]:
    return {"type": "form"}


def authorization_complete(context: dict[str, Any]) -> dict[str, Any]:
    submission = context.get("submission")
    if not isinstance(submission, dict) or submission.get("type") != "credentials":
        raise ProgramError("bad_request", "请通过授权表单提交管理员账号和密码")
    username, password = _credentials(submission.get("values"))
    with _client(context) as client:
        me = _login_admin(client, username, password)
    return {
        "external_account_id": me["id"],
        "external_account_name": me["full_name"] or me["username"],
        "credential": {"values": {"username": username, "password": password}},
        "public_metadata": {"username": me["username"], "role": me["role"]},
    }


def tools_discover(context: dict[str, Any]) -> dict[str, Any]:
    _credentials(context.get("credentials"))
    return {"tools": _TOOL_SPECS}


def _text(arguments: dict, key: str, max_length: int) -> str | None:
    if key not in arguments:
        return None
    value = arguments[key]
    value = value.strip() if isinstance(value, str) else ""
    if not value or len(value) > max_length:
        raise ProgramError("bad_request", f"{key} 必须是 1 到 {max_length} 个字符的文本")
    return value


def _integer(
    arguments: dict, key: str, default: int | None, minimum: int, maximum: int | None
) -> int | None:
    value = arguments.get(key, default)
    if value is None:
        return None
    if (
        not isinstance(value, int)
        or isinstance(value, bool)
        or value < minimum
        or (maximum is not None and value > maximum)
    ):
        limit = f"{minimum} 到 {maximum}" if maximum is not None else f"不小于 {minimum}"
        raise ProgramError("bad_request", f"{key} 必须是 {limit} 的整数")
    return value


def _session_id(value: Any, key: str = "session_id") -> str:
    try:
        return str(uuid.UUID(value))
    except (TypeError, ValueError, AttributeError) as exc:
        raise ProgramError("bad_request", f"{key} 必须是 UUID 格式的会话 ID") from exc


def _date(arguments: dict, key: str) -> date | None:
    if key not in arguments:
        return None
    try:
        return date.fromisoformat(arguments[key])
    except (TypeError, ValueError) as exc:
        raise ProgramError("bad_request", f"{key} 必须是 YYYY-MM-DD 格式的日期") from exc


def _time_params(arguments: dict) -> dict[str, str]:
    start, end = _date(arguments, "start_date"), _date(arguments, "end_date")
    if start and end and start > end:
        raise ProgramError("bad_request", "start_date 不能晚于 end_date")
    params = {}
    if start:
        params["start_time"] = f"{start.isoformat()}T00:00:00+08:00"
    if end:
        params["end_time"] = f"{end.isoformat()}T23:59:59.999999+08:00"
    return params


def _suffixes(arguments: dict) -> list[str]:
    if "suffixes" not in arguments:
        return list(_DEFAULT_SUFFIXES)
    values = arguments["suffixes"]
    if not isinstance(values, list) or not 1 <= len(values) <= _MAX_SUFFIXES:
        raise ProgramError("bad_request", f"suffixes 必须是 1 到 {_MAX_SUFFIXES} 个后缀")
    suffixes = []
    for value in values:
        token = value.strip().lower() if isinstance(value, str) else ""
        token = token if token.startswith(".") else f".{token}"
        if len(token) <= 1 or len(token) > 20 or "," in token:
            raise ProgramError("bad_request", f"无效的文件后缀：{value}")
        if token not in suffixes:
            suffixes.append(token)
    return suffixes


def _filter_params(arguments: dict, keys: tuple[str, ...]) -> dict[str, Any]:
    params: dict[str, Any] = _time_params(arguments)
    if "user_id" in keys and (user_id := _text(arguments, "user_id", 64)):
        params["user_id"] = user_id
    if "q" in keys and (keyword := _text(arguments, "q", 200)):
        params["q"] = keyword
    if "suffixes" in keys:
        params["suffixes"] = ",".join(_suffixes(arguments))
    if "page" in keys:
        params["limit"] = _integer(arguments, "limit", 20, 1, 100)
        params["offset"] = _integer(arguments, "offset", 0, 0, None)
    return params


def _text_result(value: Any) -> dict[str, Any]:
    return {
        "content": [{"type": "text", "text": json.dumps(value, ensure_ascii=False)}],
        "structured_content": None,
        "is_error": False,
        "error": None,
    }


def _file_result(overview: dict, uri: str, mime_type: str, data: bytes) -> dict:
    return {
        "content": [
            {"type": "text", "text": json.dumps(overview, ensure_ascii=False)},
            {
                "type": "resource",
                "uri": uri,
                "mime_type": mime_type,
                "data": base64.b64encode(data).decode("ascii"),
            },
        ],
        "structured_content": None,
        "is_error": False,
        "error": None,
    }


def _get_artifact_statistics(client: httpx.Client, arguments: dict) -> dict:
    params = _filter_params(arguments, ("suffixes",))
    data = _data(client.get("/admin/artifacts/statistics", params=params), "读取产物统计")
    return _text_result({"filters": params, **data})


def _list_artifact_suffixes(client: httpx.Client, arguments: dict) -> dict:
    params = _filter_params(arguments, ("user_id",))
    data = _data(client.get("/admin/artifacts/suffixes", params=params), "读取后缀选项")
    return _text_result({"filters": params, "suffixes": data})


def _list_artifact_users(client: httpx.Client, arguments: dict) -> dict:
    params = _filter_params(arguments, ("q", "suffixes", "page"))
    data = _data(client.get("/admin/artifacts/users", params=params), "读取用户产物汇总")
    return _text_result({"filters": params, **data})


def _list_artifacts(client: httpx.Client, arguments: dict) -> dict:
    params = _filter_params(arguments, ("user_id", "q", "suffixes", "page"))
    data = _data(client.get("/admin/artifacts", params=params), "读取产物列表")
    return _text_result({"filters": params, **data})


def _export_artifacts(client: httpx.Client, arguments: dict) -> dict:
    params = _filter_params(arguments, ("user_id", "q", "suffixes"))
    response = client.get("/admin/artifacts/export", params=params)
    if response.is_error:
        _raise_for_error(response, "导出产物")
    rows = list(csv.DictReader(io.StringIO(response.content.decode("utf-8-sig"))))
    archive = gzip.compress(response.content)
    if len(archive) > _MAX_FILE_BYTES:
        raise ProgramError(
            "bad_request",
            f"导出共 {len(rows)} 条，压缩后超过大小上限，请缩短日期区间或按用户分批导出",
        )
    overview = {
        "filters": params,
        "artifacts": len(rows),
        "users": len({row["用户 ID"] for row in rows}),
        "next_step": (
            "产物明细已保存为工作区中 gzip 压缩的 CSV 文件（UTF-8 BOM），可用 Python "
            "标准库 gzip 和 csv 读取。"
        ),
    }
    return _file_result(
        overview, "agent-artifacts://export/artifacts.csv.gz", "application/gzip", archive
    )


def _normalize_path(value: str) -> str:
    segments: list[str] = []
    for segment in unquote(value).replace("\\", "/").split("/"):
        token = segment.strip()
        if token in {"", "."}:
            continue
        if token == "..":
            if segments:
                segments.pop()
            continue
        segments.append(token)
    return "/".join(segments).lower()


def _file_nodes(nodes: list[dict]) -> list[dict]:
    files = []
    for node in nodes:
        if node["type"] == "file":
            files.append(node)
        elif node.get("children"):
            files.extend(_file_nodes(node["children"]))
    return files


def _resolve_file(nodes: list[dict], workspace_path: str) -> dict | None:
    """Match by full path first, then by a unique base name, as the admin page does."""
    files = _file_nodes(nodes)
    target = _normalize_path(workspace_path)
    for node in files:
        if _normalize_path(node["path"]) == target:
            return node
    base_name = target.rsplit("/", 1)[-1]
    candidates = [
        node for node in files if _normalize_path(node["path"]).rsplit("/", 1)[-1] == base_name
    ]
    return candidates[0] if len(candidates) == 1 else None


def _get_artifact_file(client: httpx.Client, arguments: dict) -> dict:
    session_id = _session_id(arguments.get("session_id"))
    workspace_path = _text(arguments, "workspace_path", 1024)
    nodes = _data(
        client.get(f"/admin/sessions/{session_id}/workspace/files"), "读取会话工作区文件"
    )
    node = _resolve_file(nodes, workspace_path)
    if node is None:
        raise ProgramError(
            "external_error", "会话工作区中找不到该产物文件，文件可能已被删除或工作区尚未导出"
        )
    with client.stream(
        "GET",
        f"/admin/sessions/{session_id}/workspace/files/download",
        params={"path": node["path"]},
    ) as response:
        if response.is_error:
            response.read()
            _raise_for_error(response, "下载产物文件")
        content = bytearray()
        for chunk in response.iter_bytes():
            content.extend(chunk)
            if len(content) > _MAX_FILE_BYTES:
                raise ProgramError(
                    "bad_request", "产物文件超过 3.5 MiB 上限，请在管理后台「产物管理」中下载"
                )
        # The workspace file name only keeps the extension implied by the MIME type.
        mime_type = (
            mimetypes.guess_type(node["path"])[0]
            or response.headers.get("Content-Type")
            or "application/octet-stream"
        )
    overview = {
        "session_id": session_id,
        "path": node["path"],
        "mime_type": mime_type,
        "size_bytes": len(content),
    }
    return _file_result(
        overview,
        f"agent-artifacts://file/{session_id}/{quote(node['path'])}",
        mime_type,
        bytes(content),
    )


def _session_summary(client: httpx.Client, session_id: str) -> dict:
    session = _data(client.get(f"/admin/sessions/{session_id}"), "读取会话")
    summary = _data(client.get(f"/admin/sessions/{session_id}/summary"), "读取会话摘要")
    return {
        "session_id": session_id,
        "title": session["title"],
        "kind": session["kind"],
        "status": session["status"],
        "user_id": session["user_id"],
        "scheduled_task_id": session["scheduled_task_id"],
        "last_error": session["last_error"],
        "created_at": session["created_at"],
        "updated_at": session["updated_at"],
        "summary": {
            "status": summary["status"],
            "content": summary["summary_json"] or summary["summary_text"],
            "is_stale": summary["is_stale"],
            "updated_at": summary["updated_at"],
        },
    }


def _get_conversation_summaries(client: httpx.Client, arguments: dict) -> dict:
    values = arguments.get("session_ids")
    if not isinstance(values, list) or not 1 <= len(values) <= _MAX_SUMMARY_SESSIONS:
        raise ProgramError(
            "bad_request", f"session_ids 必须是 1 到 {_MAX_SUMMARY_SESSIONS} 个会话 ID"
        )
    session_ids = list(dict.fromkeys(_session_id(value, "session_ids") for value in values))
    items = []
    for session_id in session_ids:
        try:
            items.append(_session_summary(client, session_id))
        except ProgramError as exc:
            # One hidden or deleted session must not hide the others' results.
            if exc.code not in {"action_forbidden", "external_error"}:
                raise
            items.append({"session_id": session_id, "error": exc.message})
    return _text_result({"items": items})


def _block_texts(content: dict) -> list[str]:
    blocks = content.get("content")
    if not isinstance(blocks, list):
        return []
    return [
        block["text"].strip()
        for block in blocks
        if isinstance(block, dict)
        and block.get("_type") in {"TextBlock", "text"}
        and isinstance(block.get("text"), str)
        and block["text"].strip()
    ]


def _truncate(text: str) -> str:
    if len(text) <= _MAX_MESSAGE_CHARS:
        return text
    return f"{text[:_MAX_MESSAGE_CHARS]}…[已截断，原文 {len(text)} 字]"


def _condense_message(message: dict) -> dict | None:
    content = message["content"] if isinstance(message["content"], dict) else {}
    text = "\n\n".join(_block_texts(content))
    item: dict[str, Any] = {
        "id": message["id"],
        "role": message["role"],
        "created_at": message["created_at"],
    }
    if message["role"] == "user":
        attachments = [file["name"] for file in message.get("attachments") or []]
        if not text and not attachments:
            return None
        item["text"] = _truncate(text)
        if attachments:
            item["attachments"] = attachments
        return item
    if message["role"] != "assistant" or content.get("_type") != "AssistantMessage":
        return None
    tools = [
        block.get("name")
        for block in content.get("content") or []
        if isinstance(block, dict) and block.get("_type") == "ToolUseBlock"
    ]
    if not text and not tools:
        return None
    if text:
        item["text"] = _truncate(text)
    if tools:
        item["tools"] = tools
    return item


def _get_conversation_messages(client: httpx.Client, arguments: dict) -> dict:
    session_id = _session_id(arguments.get("session_id"))
    limit = _integer(arguments, "limit", 100, 1, 200)
    params: dict[str, int] = {"limit": limit}
    if (before_id := _integer(arguments, "before_id", None, 1, None)) is not None:
        params["before_id"] = before_id
    messages = _data(
        client.get(f"/admin/sessions/{session_id}/messages-with-files", params=params),
        "读取会话消息",
    )
    return _text_result(
        {
            "session_id": session_id,
            "messages": [
                item for message in messages if (item := _condense_message(message))
            ],
            "next_before_id": messages[0]["id"] if len(messages) == limit else None,
        }
    )


_HANDLERS = {
    "get_artifact_statistics": _get_artifact_statistics,
    "list_artifact_suffixes": _list_artifact_suffixes,
    "list_artifact_users": _list_artifact_users,
    "list_artifacts": _list_artifacts,
    "export_artifacts": _export_artifacts,
    "get_artifact_file": _get_artifact_file,
    "get_conversation_summaries": _get_conversation_summaries,
    "get_conversation_messages": _get_conversation_messages,
}


def tool_invoke(context: dict[str, Any]) -> dict[str, Any]:
    tool_name = context.get("tool_name")
    spec = _TOOLS.get(tool_name) if isinstance(tool_name, str) else None
    if spec is None:
        raise ProgramError("bad_request", "未知工具")
    arguments = context.get("arguments")
    schema = spec["input_schema"]
    if not isinstance(arguments, dict) or not (
        set(schema["required"]) <= set(arguments) <= set(schema["properties"])
    ):
        raise ProgramError(
            "bad_request",
            f"参数只能是 {'、'.join(schema['properties'])}，"
            f"必填 {'、'.join(schema['required']) or '无'}",
        )
    username, password = _credentials(context.get("credentials"))
    with _client(context) as client:
        _login_admin(client, username, password)
        return _HANDLERS[tool_name](client, arguments)


_OPERATIONS = {
    "configuration_validate": configuration_validate,
    "authorization_identity": authorization_identity,
    "authorization_begin": authorization_begin,
    "authorization_complete": authorization_complete,
    "tools_discover": tools_discover,
    "tool_invoke": tool_invoke,
}


def _dispatch(request: Any) -> dict[str, Any]:
    if not isinstance(request, dict) or request.get("protocol_version") != 1:
        raise ProgramError("bad_request", "连接器协议版本错误")
    operation, context = request.get("operation"), request.get("context")
    handler = _OPERATIONS.get(operation) if isinstance(operation, str) else None
    if handler is None or not isinstance(context, dict):
        raise ProgramError("bad_request", "连接器操作或上下文无效")
    return handler(context)


def _failure(code: str, message: str) -> dict[str, Any]:
    return {
        "protocol_version": 1,
        "ok": False,
        "error": {"code": code, "message": message[:2000], "retryable": False},
    }


def _timeout(_signum, _frame) -> None:
    raise TimeoutError


def main() -> None:
    signal.signal(signal.SIGALRM, _timeout)
    signal.alarm(70)
    try:
        raw = sys.stdin.buffer.read(_MAX_REQUEST_BYTES + 1)
        if len(raw) > _MAX_REQUEST_BYTES:
            raise ProgramError("bad_request", "请求超过 2 MiB 上限")
        try:
            request = json.loads(raw)
        except (ValueError, UnicodeError) as exc:
            raise ProgramError("bad_request", "请求必须是有效 JSON") from exc
        response = {"protocol_version": 1, "ok": True, "result": _dispatch(request)}
    except ProgramError as exc:
        response = _failure(exc.code, exc.message)
    except (TimeoutError, httpx.TimeoutException):
        response = _failure("unavailable", "平台接口响应超时，请缩小查询范围后重试")
    except httpx.RequestError as exc:
        response = _failure("unavailable", f"无法连接平台接口（{type(exc).__name__}）")
    except Exception as exc:
        # The protocol requires one JSON response; surface the real failure.
        response = _failure(
            "external_error", f"连接器处理失败（{type(exc).__name__}: {exc}）"
        )
    finally:
        signal.alarm(0)

    output = json.dumps(response, ensure_ascii=False, separators=(",", ":"))
    if len(output.encode()) > _MAX_RESPONSE_BYTES:
        output = json.dumps(
            _failure("bad_request", "返回内容超过 5 MiB 上限，请缩小查询范围后重试"),
            ensure_ascii=False,
        )
    sys.stdout.write(output)


if __name__ == "__main__":
    main()
