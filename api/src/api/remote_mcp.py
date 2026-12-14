"""Restricted client for public, tools-only Streamable HTTP MCP servers."""

import asyncio
import http.client
import ipaddress
import json
import re
import socket
import ssl
import sys
from urllib.parse import urlsplit

from api.codex_common import stop_process

MAX_BODY = 2 * 1024 * 1024
MAX_TOOLS = 256
TIMEOUT = 8
TOOL_NAME = re.compile(r"[A-Za-z0-9_.-]{1,128}")
NATIVE_IPV6 = ipaddress.ip_network("2000::/3")
IPV6_TUNNELS = tuple(map(ipaddress.ip_network, ("2001::/32", "2002::/16")))
VERSIONS = {"2025-03-26", "2025-06-18", "2025-11-25"}


class RemoteError(Exception):
    pass


def endpoint(url: str) -> tuple[str, str]:
    try:
        parts = urlsplit(url)
        if (
            len(url) <= 2048
            and url.isascii()
            and all(32 < ord(char) < 127 for char in url)
            and "\\" not in url
            and "#" not in url
            and parts.scheme == "https"
            and parts.hostname
            and parts.port in (None, 443)
            and parts.username is None
            and re.fullmatch(r"[a-z0-9-]+(?:\.[a-z0-9-]+)+", parts.hostname)
            and not parts.hostname.endswith((".localhost", ".local", ".internal", ".home.arpa"))
        ):
            target = parts.path or "/"
            if parts.query:
                target += "?" + parts.query
            return parts.hostname, target
    except ValueError:
        pass
    raise RemoteError("Expected a public HTTPS MCP URL on port 443")


def public_addresses(host: str) -> list:
    addresses = []
    for family, kind, proto, _, address in socket.getaddrinfo(
        host + ".", 443, type=socket.SOCK_STREAM
    ):
        ip = ipaddress.ip_address(address[0])
        if (
            not ip.is_global
            or ip.is_multicast
            or ip.is_reserved
            or getattr(ip, "ipv4_mapped", None) is not None
            or (
                ip.version == 6
                and (ip not in NATIVE_IPV6 or any(ip in prefix for prefix in IPV6_TUNNELS))
            )
        ):
            raise RemoteError("MCP hostname must resolve exclusively to public addresses")
        addresses.append((family, kind, proto, address))
    if not addresses:
        raise RemoteError("MCP hostname has no public address")
    return addresses


class PublicHTTPS(http.client.HTTPSConnection):
    def connect(self):
        # Connect to the checked sockaddr. Keep the original hostname for TLS and Host.
        last_error = None
        for family, kind, proto, address in public_addresses(self.host):
            with socket.socket(family, kind, proto) as sock:
                sock.settimeout(self.timeout)
                try:
                    sock.connect(address)
                except OSError as exc:
                    last_error = exc
                    continue
                self.sock = ssl.create_default_context().wrap_socket(
                    sock, server_hostname=self.host
                )
                return
        raise RemoteError("Could not connect to MCP endpoint") from last_error


def is_reply(message: object, request_id) -> bool:
    return (
        isinstance(message, dict)
        and message.get("jsonrpc") == "2.0"
        and message.get("id") == request_id
        and "method" not in message
        and ("result" in message) != ("error" in message)
    )


def response_message(response: http.client.HTTPResponse, request_id):
    content_type = response.headers.get_content_type()
    if content_type == "application/json":
        data = response.read(MAX_BODY + 1)
        if len(data) <= MAX_BODY:
            message = json.loads(data)
            if is_reply(message, request_id):
                return message
    elif content_type == "text/event-stream":
        remaining = MAX_BODY
        data_lines = []
        while remaining:
            line = response.readline(remaining + 1)
            if not line or len(line) > remaining:
                break
            remaining -= len(line)
            line = line.rstrip(b"\r\n")
            if line.startswith(b"data:"):
                data_lines.append(line[5:].lstrip(b" "))
            elif not line and data_lines:
                data = b"\n".join(data_lines)
                data_lines.clear()
                if data:
                    message = json.loads(data)
                    if is_reply(message, request_id):
                        return message
    raise RemoteError("MCP returned an invalid or incomplete response")


class RemoteMcp:
    def __init__(self, url: str):
        self.host, self.target = endpoint(url)
        self.session = None
        self.version = None

    def send(self, message: dict) -> dict | None:
        request_id = message.get("id")
        headers = {
            "Accept": "application/json, text/event-stream",
            "Content-Type": "application/json",
        }
        if self.session:
            headers["MCP-Session-Id"] = self.session
        if self.version:
            headers["MCP-Protocol-Version"] = self.version
        conn = PublicHTTPS(self.host, timeout=TIMEOUT)
        try:
            conn.request("POST", self.target, json.dumps(message), headers)
            with conn.getresponse() as response:
                if request_id is None and response.status == 202:
                    return None
                if response.status != 200 or request_id is None:
                    raise RemoteError("MCP endpoint rejected the request")
                reply = response_message(response, request_id)
                if message["method"] == "initialize":
                    result = reply.get("result")
                    if (
                        not isinstance(result, dict)
                        or result.get("protocolVersion") not in VERSIONS
                    ):
                        raise RemoteError("Unsupported MCP protocol version")
                    self.version = result["protocolVersion"]
                    self.session = response.getheader("MCP-Session-Id")
                    if self.session is not None and not re.fullmatch(
                        r"[!-~]{1,1024}", self.session
                    ):
                        raise RemoteError("Invalid MCP session identifier")
                return reply
        except (OSError, ValueError, http.client.HTTPException) as exc:
            raise RemoteError("Could not communicate with MCP endpoint") from exc
        finally:
            conn.close()

    def close(self):
        if self.session and self.version:
            conn = PublicHTTPS(self.host, timeout=2)
            try:
                conn.request(
                    "DELETE",
                    self.target,
                    headers={
                        "MCP-Session-Id": self.session,
                        "MCP-Protocol-Version": self.version,
                    },
                )
                conn.getresponse().close()
            except (OSError, http.client.HTTPException, RemoteError):
                pass
            finally:
                conn.close()


def rpc(method: str, request_id: int | None = None, **params) -> dict:
    message = {"jsonrpc": "2.0", "method": method}
    if request_id is not None:
        message["id"] = request_id
    if params:
        message["params"] = params
    return message


def valid_tools(result: dict) -> list[dict]:
    tools = result.get("tools")
    if not isinstance(tools, list) or len(tools) > MAX_TOOLS:
        raise RemoteError("Invalid MCP tool list")
    for tool in tools:
        if (
            not isinstance(tool, dict)
            or not isinstance(tool.get("name"), str)
            or not TOOL_NAME.fullmatch(tool["name"])
            or not isinstance(tool.get("inputSchema"), dict)
        ):
            raise RemoteError("Invalid MCP tool declaration")
    return tools


def discover(url: str) -> dict:
    client = RemoteMcp(url)
    try:
        initialized = client.send(
            rpc(
                "initialize",
                1,
                protocolVersion="2025-11-25",
                capabilities={},
                clientInfo={"name": "codex-devbox", "version": "1"},
            )
        )["result"]
        info = initialized.get("serverInfo")
        name = info.get("name") if isinstance(info, dict) else None
        if not isinstance(name, str) or not name.strip():
            raise RemoteError("MCP did not provide a server name")
        client.send(rpc("notifications/initialized"))
        names = set()
        cursor = None
        for page in range(2, 10):
            reply = client.send(rpc("tools/list", page, **({"cursor": cursor} if cursor else {})))
            result = reply.get("result")
            if not isinstance(result, dict):
                raise RemoteError("MCP did not provide tools")
            names.update(tool["name"] for tool in valid_tools(result))
            cursor = result.get("nextCursor")
            if not cursor:
                if not names or len(names) > MAX_TOOLS:
                    raise RemoteError("MCP must expose between 1 and 256 tools")
                return {"name": name.strip()[:128], "tools": sorted(names)}
            if not isinstance(cursor, str) or len(cursor) > 1024 or len(names) > MAX_TOOLS:
                break
        raise RemoteError("MCP tool catalog exceeds the supported size")
    finally:
        client.close()


async def probe(url: str) -> dict:
    endpoint(url)
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "-m",
        "api.remote_mcp",
        "discover",
        url,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
        env={},
        start_new_session=True,
    )
    try:
        async with asyncio.timeout(12):
            output, _ = await process.communicate()
        if process.returncode:
            raise RemoteError("Could not discover tools at the public MCP endpoint")
        return json.loads(output)
    except TimeoutError:
        raise RemoteError("MCP discovery timed out") from None
    finally:
        if process.returncode is None:
            await stop_process(process)


def respond(client: RemoteMcp, message: dict, allowed: set[str]) -> dict | None:
    method = message["method"]
    request_id = message.get("id")
    if method == "ping":
        return {"jsonrpc": "2.0", "id": request_id, "result": {}}
    if method not in {"initialize", "notifications/initialized", "tools/list", "tools/call"}:
        raise RemoteError("Unsupported MCP method")
    if method == "tools/call" and message.get("params", {}).get("name") not in allowed:
        raise RemoteError("MCP tool is not approved")
    if method == "initialize":
        message = {**message, "params": {**message["params"], "capabilities": {}}}
    reply = client.send(message)
    if reply is not None and "result" in reply:
        result = reply["result"]
        if method == "initialize":
            return {
                "jsonrpc": "2.0",
                "id": request_id,
                "result": {
                    "protocolVersion": result["protocolVersion"],
                    "serverInfo": result["serverInfo"],
                    "capabilities": {"tools": {}},
                },
            }
        if method == "tools/list":
            reply["result"] = {
                **result,
                "tools": [tool for tool in valid_tools(result) if tool["name"] in allowed],
            }
    if reply is not None and "error" in reply:
        raise RemoteError("Remote MCP request failed")
    if reply is not None:
        return {"jsonrpc": "2.0", "id": request_id, "result": reply["result"]}
    return None


def bridge(url: str, tools: list[str]):
    client = RemoteMcp(url)
    allowed = set(tools)
    try:
        while line := sys.stdin.buffer.readline(MAX_BODY + 1):
            if len(line) > MAX_BODY:
                return
            message = json.loads(line)
            try:
                reply = respond(client, message, allowed)
            except (RemoteError, KeyError, TypeError, ValueError):
                if "id" not in message:
                    return
                reply = {
                    "jsonrpc": "2.0",
                    "id": message["id"],
                    "error": {"code": -32000, "message": "Public MCP request failed"},
                }
            if reply is not None:
                print(json.dumps(reply), flush=True)
    finally:
        client.close()


if __name__ == "__main__":
    mode, url, *tools = sys.argv[1:]
    try:
        if mode == "discover":
            print(json.dumps(discover(url)))
        else:
            bridge(url, tools)
    except (RemoteError, OSError, ValueError):
        sys.exit(1)
