import hashlib
import json
import os
import platform
import re
import signal
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path
from typing import Any

_PROVIDER_ROOT = Path(__file__).parent
_VENDOR_ROOT = _PROVIDER_ROOT / "vendor"
_CLI_ARCHIVE = "wps365-cli-x86_64-unknown-linux-gnu.tar.gz"
_SPEC_FILES = ("spec/api.yaml", "spec/curated.yaml")
_CLI_TIMEOUT = "60s"
_PROCESS_TIMEOUT_SECONDS = 70
_PASSTHROUGH_ENV = {
    "HTTP_PROXY",
    "HTTPS_PROXY",
    "NO_PROXY",
    "SSL_CERT_DIR",
    "SSL_CERT_FILE",
    "LANG",
    "LC_ALL",
}
_API_ERROR = re.compile(r"api request failed with status (\d+)")

_TOOL_POLICIES = {
    "search_commands": ("read", "safe", "not_required"),
    "execute_read_command": ("read", "safe", "not_required"),
    "execute_write_command": ("write", "never", "not_required"),
    "execute_confirmed_write_command": ("write", "never", "user_required"),
    "execute_destructive_command": ("destructive", "never", "user_required"),
}
_SEARCH_SCHEMA = {
    "type": "object",
    "properties": {
        "query": {"type": "string", "description": "命令名、名称片段或中文关键词；空串列出全部"},
        "offset": {"type": "integer", "minimum": 0},
        "limit": {"type": "integer", "minimum": 1, "maximum": 20},
    },
    "required": ["query"],
    "additionalProperties": False,
}
_CALL_SCHEMA = {
    "type": "object",
    "properties": {
        "name": {"type": "string", "description": "search_commands 返回的命令名"},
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


def _token_from_context(context: dict[str, Any]) -> str:
    credentials = context.get("credentials")
    if not isinstance(credentials, dict):
        raise ProgramError("authorization_required", "WPS 365 凭据不存在")
    token = credentials.get("access_token")
    if not isinstance(token, str) or not token.strip():
        raise ProgramError("authorization_required", "WPS 365 凭据不存在或已失效")
    return token.strip()


def _catalog() -> dict[str, Any]:
    return json.loads((_PROVIDER_ROOT / "catalog.json").read_text(encoding="utf-8"))


def _validate_arguments(
    value: Any, schema: dict[str, Any], path: str = "arguments"
) -> None:
    expected = schema.get("type")
    valid = {
        "object": isinstance(value, dict),
        "array": isinstance(value, list),
        "string": isinstance(value, str),
        "integer": isinstance(value, int) and not isinstance(value, bool),
        "boolean": isinstance(value, bool),
    }
    if expected is not None and not valid.get(expected, False):
        raise ProgramError("bad_request", f"{path} 必须是 {expected}")
    if expected == "integer":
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


def _prepare_runtime(runtime_root: Path) -> Path:
    if platform.system() != "Linux" or platform.machine().lower() not in {
        "x86_64",
        "amd64",
    }:
        raise ProgramError("unavailable", "WPS 365 连接器运行时仅支持 Linux amd64")
    try:
        checksums = json.loads((_VENDOR_ROOT / "checksums.json").read_text())
        for name in (_CLI_ARCHIVE, *_SPEC_FILES):
            digest = hashlib.sha256((_VENDOR_ROOT / name).read_bytes()).hexdigest()
            if digest != checksums[name]:
                raise ValueError(f"checksum mismatch: {name}")
        spec_root = runtime_root / "config" / "spec"
        spec_root.mkdir(parents=True)
        for name in _SPEC_FILES:
            (spec_root / Path(name).name).write_bytes((_VENDOR_ROOT / name).read_bytes())
        with tarfile.open(_VENDOR_ROOT / _CLI_ARCHIVE, "r:gz") as source:
            member = source.getmember("wps365-cli")
            if not member.isfile() or member.size > 80 * 1024 * 1024:
                raise ValueError("invalid runtime archive")
            stream = source.extractfile(member)
            if stream is None:
                raise ValueError("missing runtime binary")
            binary = runtime_root / "wps365-cli"
            binary.write_bytes(stream.read())
            binary.chmod(0o700)
    except (OSError, KeyError, ValueError, tarfile.TarError) as exc:
        raise ProgramError("external_error", "WPS 365 CLI 运行时校验失败") from exc
    return binary


def _command_line(tool: dict[str, Any], arguments: dict[str, Any]) -> list[str]:
    cli = tool["cli"]
    options = []
    for key, flag in cli["flags"].items():
        if key not in arguments:
            continue
        value = arguments[key]
        values = value if isinstance(value, list) else [value]
        for item in values:
            text = str(item).lower() if isinstance(item, bool) else str(item)
            options.append(f"--{flag}={text}")
    positionals = [arguments[key] for key in cli["args"] if key in arguments]
    return [*cli["command"], *options, "--", *positionals]


def _cli_error(return_code: int, stderr: str) -> ProgramError:
    message = stderr.strip() or "WPS 365 CLI 执行失败"
    if return_code == 3:
        return ProgramError("bad_request", message)
    match = _API_ERROR.search(message)
    if match is None:
        return ProgramError(
            "unavailable", f"WPS 365 请求失败或超时；写操作可能已完成，请先核实操作状态：{message}"
        )
    status = int(match.group(1))
    if status == 401:
        return ProgramError("authorization_required", "WPS 365 授权已失效，请重新授权")
    if status == 429:
        return ProgramError("rate_limited", f"WPS 365 请求过于频繁，请稍后再试：{message}")
    if status >= 500:
        return ProgramError(
            "unavailable", f"WPS 365 服务暂时不可用：{message}", retryable=True
        )
    return ProgramError("external_error", message)


def _run_cli(token: str, tool: dict[str, Any], arguments: dict[str, Any]) -> str:
    with tempfile.TemporaryDirectory(prefix="poco-wps365-") as directory:
        runtime_root = Path(directory)
        binary = _prepare_runtime(runtime_root)
        environment = {
            key: value for key, value in os.environ.items() if key in _PASSTHROUGH_ENV
        }
        environment.update(
            {
                "HOME": str(runtime_root),
                "WPS365_CONFIG_DIR": str(runtime_root / "config"),
                "WPS365_KEYRING_BACKEND": "file",
                "WPS365_AUTH": "delegated",
                "WPS365_SPEC_AUTO_DOWNLOAD": "false",
                "WPS365_ACCESS_TOKEN": token,
            }
        )
        command = [
            str(binary),
            "-o",
            "json",
            "--timeout",
            _CLI_TIMEOUT,
            *_command_line(tool, arguments),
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
                    "unavailable", "WPS 365 请求超时；写操作可能已完成，请先核实操作状态"
                ) from exc
            stdout_file.seek(0)
            stderr_file.seek(0)
            stdout = stdout_file.read().decode("utf-8", errors="replace")
            stderr = stderr_file.read().decode("utf-8", errors="replace")
    if return_code != 0:
        raise _cli_error(return_code, stderr)
    return stdout.strip()


def configuration_validate(_context: dict[str, Any]) -> dict[str, Any]:
    return {}


def tools_discover(context: dict[str, Any]) -> dict[str, Any]:
    _token_from_context(context)
    revision = _catalog()["source"]["spec_sha256"]["curated.yaml"]
    descriptions = {
        "search_commands": "搜索包内固定的 WPS 365 命令目录，返回命令说明、参数、示例、风险和调用入口；支持分页。",
        "execute_read_command": "调用目录中标记为只读的 WPS 365 命令。先使用 search_commands 获取参数。",
        "execute_write_command": "调用目录中的普通写入命令，禁止自动重试。",
        "execute_confirmed_write_command": "经用户确认后调用发送、分享、邀请、结束会议或导入覆盖等敏感写入命令，禁止重试。",
        "execute_destructive_command": "经用户确认后调用删除或移除类命令，禁止重试。",
    }
    return {
        "tools": [
            {
                "key": name,
                "upstream_name": name,
                "description": descriptions[name],
                "input_schema": _SEARCH_SCHEMA
                if name == "search_commands"
                else _CALL_SCHEMA,
                "effect": effect,
                "retry_policy": retry,
                "confirmation": confirmation,
                "source_revision": revision,
            }
            for name, (effect, retry, confirmation) in _TOOL_POLICIES.items()
        ]
    }


def _search_commands(
    arguments: dict[str, Any], catalog: dict[str, Any]
) -> dict[str, Any]:
    query = arguments["query"].strip().casefold()
    terms = query.split()
    matches = [
        tool
        for tool in catalog["tools"]
        if all(
            term
            in " ".join((tool["name"], tool["summary"], tool["description"])).casefold()
            for term in terms
        )
    ]
    matches.sort(
        key=lambda tool: (
            tool["name"].casefold() != query,
            not tool["name"].casefold().startswith(query),
            tool["name"],
        )
    )
    offset = arguments.get("offset", 0)
    limit = arguments.get("limit", 10)
    page = [
        {key: value for key, value in tool.items() if key != "cli"}
        for tool in matches[offset : offset + limit]
    ]
    return {
        "total": len(matches),
        "commands": page,
        "next_offset": offset + len(page)
        if offset + len(page) < len(matches)
        else None,
    }


def tool_invoke(context: dict[str, Any]) -> dict[str, Any]:
    name = context.get("tool_name")
    if not isinstance(name, str) or name not in _TOOL_POLICIES:
        raise ProgramError("action_forbidden", "WPS 365 调用入口未获清单授权")
    arguments = context.get("arguments")
    _validate_arguments(
        arguments, _SEARCH_SCHEMA if name == "search_commands" else _CALL_SCHEMA
    )
    token = _token_from_context(context)
    catalog = _catalog()
    if name == "search_commands":
        payload = _search_commands(arguments, catalog)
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
        raise ProgramError("action_forbidden", "WPS 365 命令未登记在当前包内目录")
    policy = (tool["effect"], tool["retry"], tool["confirmation"])
    if tool["dispatcher"] != name or _TOOL_POLICIES[name] != policy:
        raise ProgramError("action_forbidden", "调用入口与命令风险或确认要求不匹配")
    _validate_arguments(arguments["arguments"], tool["input_schema"])
    # 用户确认由 POCO 在启动 Provider 前消费；调用方不能自报风险或确认状态。
    output = _run_cli(token, tool, arguments["arguments"])
    try:
        data = json.loads(output)
    except ValueError as exc:
        raise ProgramError("external_error", "WPS 365 CLI 输出格式错误") from exc
    return {
        "content": [{"type": "text", "text": output}],
        "structured_content": data if isinstance(data, dict) else None,
        "is_error": False,
    }


_OPERATIONS = {
    "configuration_validate": configuration_validate,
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
