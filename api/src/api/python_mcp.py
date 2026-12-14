"""Private stdio MCP bridge. No credentials, execution or host-path tools."""

import json
import socket
import sys

PROTOCOLS = {"2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25"}


def main():
    socket_path = sys.argv[1]
    for line in sys.stdin:
        request = None
        try:
            request = json.loads(line)
            if "id" not in request:
                continue
            method = request["method"]
            if method == "initialize":
                requested = request.get("params", {}).get("protocolVersion")
                result = {
                    "protocolVersion": requested if requested in PROTOCOLS else "2024-11-05",
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "codex-devbox-python", "version": "0.1.0"},
                }
            elif method == "ping":
                result = {}
            elif method == "tools/list":
                result = {
                    "tools": [
                        {
                            "name": "run_python",
                            "description": (
                                "Execute Python in an isolated offline environment. Each call "
                                "starts fresh. NumPy (np), pandas (pd) and pyplot (plt) are "
                                "available. Read supplied files from /input/<file_id>/<name>. Save"
                                " artifacts in /work/out with csv, json, txt, py or png "
                                "extensions. No subprocesses, network or package installation. At "
                                "most three calls per turn."
                            ),
                            "inputSchema": {
                                "type": "object",
                                "properties": {"code": {"type": "string", "maxLength": 32768}},
                                "required": ["code"],
                                "additionalProperties": False,
                            },
                            "annotations": {
                                "readOnlyHint": False,
                                "destructiveHint": False,
                                "openWorldHint": False,
                            },
                        }
                    ]
                }
            elif method == "tools/call" and request.get("params", {}).get("name") == "run_python":
                arguments = request["params"].get("arguments", {})
                with socket.socket(socket.AF_UNIX) as connection:
                    connection.settimeout(110)
                    connection.connect(socket_path)
                    connection.sendall((json.dumps(arguments) + "\n").encode())
                    with connection.makefile("rb") as stream:
                        raw = stream.readline(256 * 1024)
                outcome = json.loads(raw)
                result = {
                    "content": [{"type": "text", "text": json.dumps(outcome)}],
                    "structuredContent": outcome,
                    "isError": outcome.get("status") != "completed",
                }
            else:
                print(
                    json.dumps(
                        {
                            "jsonrpc": "2.0",
                            "id": request["id"],
                            "error": {"code": -32601, "message": "Method not found"},
                        }
                    ),
                    flush=True,
                )
                continue
            response = {"jsonrpc": "2.0", "id": request["id"], "result": result}
        except Exception:
            response = {
                "jsonrpc": "2.0",
                "id": request.get("id") if isinstance(request, dict) else None,
                "error": {"code": -32603, "message": "Python bridge unavailable"},
            }
        print(json.dumps(response), flush=True)


if __name__ == "__main__":
    main()
