import hashlib
import json
import os
import platform
import signal
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path
from typing import Any

_PROVIDER_ROOT = Path(__file__).parent
_VENDOR_ROOT = _PROVIDER_ROOT / "vendor"
_CLI_ARCHIVE = "kdocs-cli-2.9.15-linux-amd64.tar.gz"
_CLI_VERSION = "2.9.15"
_CLI_TIMEOUT_MS = 20000
_PROCESS_TIMEOUT_SECONDS = 25
# 参与授权指纹计算，改动会让所有已授权连接被要求重新授权；Token 本身未变化。
_AUTHORIZATION_IDENTITY = {
    "endpoint": "https://mcp-center.wps.cn/skill_hub/mcp",
    "skill_version": "1.4.12",
}
_PASSTHROUGH_ENV = {
    "HTTP_PROXY",
    "HTTPS_PROXY",
    "NO_PROXY",
    "SSL_CERT_DIR",
    "SSL_CERT_FILE",
    "LANG",
    "LC_ALL",
}

_TOOL_POLICIES = {
    "search_tools": ("read", "safe", "not_required"),
    "execute_read_tool": ("read", "safe", "not_required"),
    "execute_write_tool": ("write", "never", "not_required"),
    "execute_confirmed_write_tool": ("write", "never", "user_required"),
    "execute_destructive_tool": ("destructive", "never", "user_required"),
    "execute_unknown_tool": ("unknown", "never", "user_required"),
}
_SEARCH_SCHEMA = {
    "type": "object",
    "properties": {
        "query": {"type": "string", "description": "工具全名、名称片段或描述关键词；空串列出全部"},
        "offset": {"type": "integer", "minimum": 0},
        "limit": {"type": "integer", "minimum": 1, "maximum": 20},
    },
    "required": ["query"],
    "additionalProperties": False,
}
_CALL_SCHEMA = {
    "type": "object",
    "properties": {
        "name": {"type": "string", "description": "search_tools 返回的官方工具名"},
        "arguments": {"type": "object", "description": "严格使用目录中 input_schema 的参数"},
    },
    "required": ["name", "arguments"],
    "additionalProperties": False,
}


class ProgramError(Exception):
    def __init__(self, code: str, message: str, *, retryable: bool = False) -> None:
        super().__init__(message)
        self.code = code
        self.message = message[:2000]
        self.retryable = retryable


def _token_from_values(values: object) -> str:
    if not isinstance(values, dict):
        raise ProgramError("bad_request", "金山文档授权信息无效")
    token = values.get("token")
    if not isinstance(token, str) or not token.strip() or len(token.strip()) > 16384:
        raise ProgramError("bad_request", "WPS Token 不能为空且长度不能超过 16384 个字符")
    return token.strip()


def _token_from_context(context: dict[str, Any]) -> str:
    credentials = context.get("credentials")
    if not isinstance(credentials, dict):
        raise ProgramError("authorization_required", "金山文档凭据不存在")
    token = credentials.get("access_token")
    if not isinstance(token, str) or not token.strip():
        raise ProgramError("authorization_required", "金山文档凭据不存在或已失效")
    return token.strip()


def _catalog() -> dict[str, Any]:
    return json.loads(
        (_PROVIDER_ROOT / "catalog.json").read_text(encoding="utf-8")
    )


def _validate_arguments(
    value: Any, schema: dict[str, Any], path: str = "arguments"
) -> None:
    expected = schema.get("type")
    valid = {
        "object": isinstance(value, dict),
        "array": isinstance(value, list),
        "string": isinstance(value, str),
        "number": isinstance(value, (int, float)) and not isinstance(value, bool),
        "integer": isinstance(value, int) and not isinstance(value, bool),
        "boolean": isinstance(value, bool),
    }
    if expected is not None and not valid.get(expected, False):
        raise ProgramError("bad_request", f"{path} 必须是 {expected}")
    if "enum" in schema and value not in schema["enum"]:
        raise ProgramError("bad_request", f"{path} 不在目录允许的取值中")
    if expected in {"integer", "number"}:
        if "minimum" in schema and value < schema["minimum"]:
            raise ProgramError("bad_request", f"{path} 小于允许的最小值")
        if "maximum" in schema and value > schema["maximum"]:
            raise ProgramError("bad_request", f"{path} 超过允许的最大值")
    if expected == "object":
        properties = schema.get("properties", {})
        missing = set(schema.get("required", [])) - value.keys()
        if missing:
            raise ProgramError(
                "bad_request", f"{path} 缺少参数：{', '.join(sorted(missing))}"
            )
        if schema.get("additionalProperties") is False:
            extra = value.keys() - properties.keys()
            if extra:
                raise ProgramError(
                    "bad_request", f"{path} 包含未登记参数：{', '.join(sorted(extra))}"
                )
        for key, child in properties.items():
            if key in value:
                _validate_arguments(value[key], child, f"{path}.{key}")
    elif expected == "array" and "items" in schema:
        for index, item in enumerate(value):
            _validate_arguments(item, schema["items"], f"{path}[{index}]")


def _extract_cli(runtime_root: Path) -> Path:
    if platform.system() != "Linux" or platform.machine().lower() not in {
        "x86_64",
        "amd64",
    }:
        raise ProgramError("unavailable", "金山文档连接器运行时仅支持 Linux amd64")
    archive = _VENDOR_ROOT / _CLI_ARCHIVE
    try:
        checksums = json.loads((_VENDOR_ROOT / "checksums.json").read_text())
        if hashlib.sha256(archive.read_bytes()).hexdigest() != checksums[_CLI_ARCHIVE]:
            raise ValueError("checksum mismatch")
        with tarfile.open(archive, "r:gz") as source:
            member = source.getmember("kdocs-cli")
            if not member.isfile() or member.size > 80 * 1024 * 1024:
                raise ValueError("invalid runtime archive")
            stream = source.extractfile(member)
            if stream is None:
                raise ValueError("missing runtime binary")
            target = runtime_root / "kdocs-cli"
            target.write_bytes(stream.read())
            target.chmod(0o700)
    except (OSError, KeyError, ValueError, tarfile.TarError) as exc:
        raise ProgramError("external_error", "金山文档 CLI 运行时校验失败") from exc
    return target


def _cli_error(stderr: str) -> ProgramError:
    try:
        payload = json.loads(stderr)
    except ValueError:
        payload = None
    if not isinstance(payload, dict):
        return ProgramError(
            "external_error", stderr.strip() or "金山文档 CLI 执行失败"
        )
    code = payload.get("code")
    status = payload.get("http_status")
    message = str(payload.get("message") or "")
    if code == 400006 or status == 401:
        return ProgramError("authorization_required", "WPS Token 无效或已过期，请重新授权")
    if code in {429001, 429002} or status == 429:
        return ProgramError(
            "rate_limited", f"金山文档已限频或熔断（{code or status}），请停止请求：{message}"
        )
    if isinstance(status, int) and status >= 500:
        return ProgramError(
            "unavailable", f"金山文档服务暂时不可用（HTTP {status}）", retryable=True
        )
    if status is None and message.startswith("request failed"):
        return ProgramError(
            "unavailable", "金山文档请求失败或超时；写操作可能已完成，请先核实操作状态"
        )
    label = f"HTTP {status}" if status else f"错误码 {code}"
    return ProgramError(
        "external_error", f"{message or '金山文档业务请求失败'}（{label}）"
    )


def _run_cli(token: str, name: str, arguments: dict[str, Any]) -> str:
    with tempfile.TemporaryDirectory(prefix="poco-kdocs-") as directory:
        runtime_root = Path(directory)
        binary = _extract_cli(runtime_root)
        args_file = runtime_root / "arguments.json"
        args_file.write_text(json.dumps(arguments, ensure_ascii=False), encoding="utf-8")
        environment = {
            key: value for key, value in os.environ.items() if key in _PASSTHROUGH_ENV
        }
        environment.update(
            {
                "HOME": str(runtime_root),
                "KDOCS_CLI_DISABLE_HELP_TELEMETRY": "1",
                "KDOCS_CLI_DISABLE_TOOLS_SEARCH_TELEMETRY": "1",
            }
        )
        command = [
            str(binary),
            "call",
            name,
            "--file",
            str(args_file),
            "--token",
            token,
            "--timeout",
            str(_CLI_TIMEOUT_MS),
        ]
        with (
            tempfile.TemporaryFile() as stdout_file,
            tempfile.TemporaryFile() as stderr_file,
        ):
            process = subprocess.Popen(
                command,
                cwd=runtime_root,
                env=environment,
                stdin=subprocess.DEVNULL,
                stdout=stdout_file,
                stderr=stderr_file,
                start_new_session=True,
            )
            try:
                return_code = process.wait(timeout=_PROCESS_TIMEOUT_SECONDS)
            except subprocess.TimeoutExpired as exc:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                process.wait()
                raise ProgramError(
                    "unavailable", "金山文档请求超时；写操作可能已完成，请先核实操作状态"
                ) from exc
            stdout_file.seek(0)
            stderr_file.seek(0)
            stdout = stdout_file.read().decode("utf-8", errors="replace")
            stderr = stderr_file.read().decode("utf-8", errors="replace")
    if return_code != 0:
        raise _cli_error(stderr)
    return stdout.strip()


def configuration_validate(_context: dict[str, Any]) -> dict[str, Any]:
    return {}


def authorization_identity(_context: dict[str, Any]) -> dict[str, Any]:
    return {"identity": _AUTHORIZATION_IDENTITY}


def authorization_begin(_context: dict[str, Any]) -> dict[str, Any]:
    return {"type": "form"}


def authorization_complete(context: dict[str, Any]) -> dict[str, Any]:
    submission = context.get("submission")
    if not isinstance(submission, dict) or submission.get("type") != "credentials":
        raise ProgramError("bad_request", "金山文档需要提交 Token")
    token = _token_from_values(submission.get("values"))
    _run_cli(token, "list_latest_items", {"page_size": 1})
    return {
        "external_account_name": "金山文档用户",
        "credential": {"values": {"access_token": token}},
        "public_metadata": {"cli_version": _CLI_VERSION},
    }


def tools_discover(context: dict[str, Any]) -> dict[str, Any]:
    _token_from_context(context)
    revision = _catalog()["source"]["registry_sha256"]
    descriptions = {
        "search_tools": "搜索包内固定的金山文档官方目录，返回工具卡、参数、风险和调用入口；支持分页。",
        "execute_read_tool": "调用目录中标记为只读的官方工具。先使用 search_tools 获取参数。",
        "execute_write_tool": "调用目录中的普通写入工具，禁止自动重试。",
        "execute_confirmed_write_tool": "经用户确认后调用分享、权限、评论、自动化或覆盖等敏感写入工具，禁止重试。",
        "execute_destructive_tool": "经用户确认后调用删除或包含删除能力的工具，禁止重试。",
        "execute_unknown_tool": "经用户确认后调用目录中风险无法确定的工具，禁止重试。",
    }
    return {
        "tools": [
            {
                "key": name,
                "upstream_name": name,
                "description": descriptions[name],
                "input_schema": _SEARCH_SCHEMA
                if name == "search_tools"
                else _CALL_SCHEMA,
                "effect": effect,
                "retry_policy": retry,
                "confirmation": confirmation,
                "source_revision": revision,
            }
            for name, (effect, retry, confirmation) in _TOOL_POLICIES.items()
        ]
    }


def _search_tools(arguments: dict[str, Any], catalog: dict[str, Any]) -> dict[str, Any]:
    query = arguments["query"].strip().casefold()
    terms = query.split()
    matches = [
        tool
        for tool in catalog["tools"]
        if all(
            term in (tool["name"] + " " + tool["description"]).casefold()
            for term in terms
        )
    ]
    # 工具卡标题沿用 CLI 命令名（如 drive.read_file），与目录中的调用名不同。
    matches.sort(
        key=lambda tool: (
            tool["name"].casefold() != query
            and not tool["description"].casefold().startswith(f"# {query}\n"),
            not tool["name"].casefold().startswith(query),
            tool["name"],
        )
    )
    offset = arguments.get("offset", 0)
    limit = arguments.get("limit", 10)
    page = matches[offset : offset + limit]
    return {
        "catalog_revision": catalog["source"]["registry_sha256"],
        "total": len(matches),
        "tools": page,
        "next_offset": offset + len(page)
        if offset + len(page) < len(matches)
        else None,
    }


def tool_invoke(context: dict[str, Any]) -> dict[str, Any]:
    name = context.get("tool_name")
    if not isinstance(name, str) or name not in _TOOL_POLICIES:
        raise ProgramError("action_forbidden", "金山文档调用入口未获清单授权")
    arguments = context.get("arguments")
    _validate_arguments(
        arguments, _SEARCH_SCHEMA if name == "search_tools" else _CALL_SCHEMA
    )
    token = _token_from_context(context)
    catalog = _catalog()
    if name == "search_tools":
        payload = _search_tools(arguments, catalog)
        return {
            "content": [
                {"type": "text", "text": json.dumps(payload, ensure_ascii=False)}
            ],
            "structured_content": payload,
            "is_error": False,
        }
    tool = next(
        (tool for tool in catalog["tools"] if tool["name"] == arguments["name"]), None
    )
    if tool is None:
        raise ProgramError("action_forbidden", "金山文档工具未登记在当前包内目录")
    policy = (tool["effect"], tool["retry"], tool["confirmation"])
    if tool["dispatcher"] != name or _TOOL_POLICIES[name] != policy:
        raise ProgramError("action_forbidden", "调用入口与工具风险或确认要求不匹配")
    _validate_arguments(arguments["arguments"], tool["input_schema"])
    # 用户确认由 POCO 在启动 Provider 前消费；调用方不能自报风险或确认状态。
    output = _run_cli(token, tool["name"], arguments["arguments"])
    try:
        data = json.loads(output)
    except ValueError as exc:
        raise ProgramError("external_error", "金山文档 CLI 输出格式错误") from exc
    return {
        "content": [{"type": "text", "text": output}],
        "structured_content": data if isinstance(data, dict) else None,
        "is_error": False,
    }


_OPERATIONS = {
    "configuration_validate": configuration_validate,
    "authorization_identity": authorization_identity,
    "authorization_begin": authorization_begin,
    "authorization_complete": authorization_complete,
    "tools_discover": tools_discover,
    "tool_invoke": tool_invoke,
}


def main() -> None:
    try:
        request = json.load(sys.stdin)
        if not isinstance(request, dict) or request.get("protocol_version") != 1:
            raise ProgramError("bad_request", "连接器协议版本错误")
        operation = request.get("operation")
        context = request.get("context")
        handler = _OPERATIONS.get(operation) if isinstance(operation, str) else None
        if handler is None or not isinstance(context, dict):
            raise ProgramError("bad_request", "连接器操作不受支持")
        response = {"protocol_version": 1, "ok": True, "result": handler(context)}
    except ProgramError as exc:
        response = {
            "protocol_version": 1,
            "ok": False,
            "error": {
                "code": exc.code,
                "message": exc.message,
                "retryable": exc.retryable,
            },
        }
    except Exception:
        response = {
            "protocol_version": 1,
            "ok": False,
            "error": {
                "code": "external_error",
                "message": "连接器程序执行失败",
                "retryable": False,
            },
        }
    json.dump(
        response, sys.stdout, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    )


if __name__ == "__main__":
    main()
