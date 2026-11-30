"""Small, bounded JSON-RPC stdio client for the official DWSIM MCP server."""
from __future__ import annotations

import json
import os
import queue
import subprocess
import threading
import time
from pathlib import Path
from typing import Any


class MCPError(RuntimeError):
    """Transport, protocol or server tool failure; never a simulated result."""


class MCPClient:
    def __init__(self, command: list[str], cwd: str | Path, trace_path: Path,
                 stderr_path: Path, timeout_s: float = 120):
        if not isinstance(command, list) or not command or not all(isinstance(x, str) and x for x in command):
            raise MCPError("mcp_command must be a non-empty list of executable and arguments.")
        if not Path(command[0]).is_absolute() or not Path(command[0]).is_file():
            raise MCPError("The first mcp_command item must be an existing absolute executable path.")
        self.command = command
        self.cwd = Path(cwd).resolve()
        if not self.cwd.is_dir():
            raise MCPError("mcp_cwd is not an existing directory.")
        self.timeout_s = float(timeout_s)
        if not 1 <= self.timeout_s <= 3600:
            raise MCPError("rpc_timeout_s must be between 1 and 3600 seconds.")
        self.trace_path = Path(trace_path)
        self.stderr_path = Path(stderr_path)
        self.process = None
        self._trace = None
        self._stderr = None
        self._reader = None
        self._lines: queue.Queue[str | None] = queue.Queue()
        self._serial = 0
        self._lock = threading.Lock()
        self.server_info: dict[str, Any] = {}
        self.tools: dict[str, dict[str, Any]] = {}
        self.usable = True

    def _record(self, direction: str, payload: Any):
        if self._trace:
            self._trace.write(json.dumps({"time_unix": time.time(), "direction": direction,
                                          "payload": payload}, ensure_ascii=False, allow_nan=False) + "\n")
            self._trace.flush()

    def start(self):
        self.trace_path.parent.mkdir(parents=True, exist_ok=True)
        self.stderr_path.parent.mkdir(parents=True, exist_ok=True)
        self._trace = self.trace_path.open("w", encoding="utf-8")
        self._stderr = self.stderr_path.open("w", encoding="utf-8")
        try:
            self.process = subprocess.Popen(self.command, cwd=str(self.cwd), stdin=subprocess.PIPE,
                stdout=subprocess.PIPE, stderr=self._stderr, text=True, encoding="utf-8", errors="strict",
                bufsize=1, shell=False, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0)
            def reader():
                try:
                    for line in self.process.stdout:
                        self._lines.put(line)
                except (UnicodeError, OSError) as exc:
                    self._lines.put(json.dumps({"transport_error": str(exc)}))
                finally:
                    self._lines.put(None)
            self._reader = threading.Thread(target=reader, name="dwsim-stdout", daemon=True)
            self._reader.start()
            answer = self.request("initialize", {"protocolVersion": "2024-11-05", "capabilities": {},
                "clientInfo": {"name": "DanielPumpAgent", "version": "1.0.0"}})
            self.server_info = answer.get("serverInfo", {})
            self.notify("notifications/initialized", {})
            listing = self.request("tools/list", {})
            tool_list = listing.get("tools")
            if not isinstance(tool_list, list):
                raise MCPError("MCP tools/list did not return a tools array.")
            self.tools = {t["name"]: t for t in tool_list if isinstance(t, dict) and isinstance(t.get("name"), str)}
            return self
        except BaseException:
            self.close()
            raise

    def notify(self, method: str, params: dict):
        with self._lock:
            self._send({"jsonrpc": "2.0", "method": method, "params": params})

    def _send(self, message: dict):
        if not self.usable:
            raise MCPError("DWSIM transport is no longer usable after a protocol failure.")
        if self.process is None or self.process.poll() is not None:
            raise MCPError("DWSIM MCP is not running. Inspect mcp_stderr.log.")
        self._record("request", message)
        try:
            self.process.stdin.write(json.dumps(message, ensure_ascii=False, allow_nan=False) + "\n")
            self.process.stdin.flush()
        except (OSError, ValueError) as exc:
            raise MCPError("Could not send a DWSIM MCP request: " + str(exc)) from exc

    def request(self, method: str, params: dict) -> dict:
        with self._lock:
            self._serial += 1
            request_id = self._serial
            self._send({"jsonrpc": "2.0", "id": request_id, "method": method, "params": params})
            deadline = time.monotonic() + self.timeout_s
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    self.usable = False
                    raise MCPError(f"DWSIM request {method} timed out after {self.timeout_s:g} s.")
                try:
                    line = self._lines.get(timeout=remaining)
                except queue.Empty as exc:
                    self.usable = False
                    raise MCPError(f"DWSIM request {method} timed out after {self.timeout_s:g} s.") from exc
                if line is None:
                    self.usable = False
                    raise MCPError("DWSIM MCP closed stdout. Inspect mcp_stderr.log.")
                if not line.strip():
                    continue
                try:
                    reply = json.loads(line)
                except json.JSONDecodeError as exc:
                    self.usable = False
                    self._record("invalid_stdout", line[:2000])
                    raise MCPError("Non-JSON data on DWSIM MCP stdout; this executable does not provide the expected protocol.") from exc
                self._record("response", reply)
                if not isinstance(reply, dict):
                    raise MCPError("Invalid MCP response type.")
                if "transport_error" in reply:
                    self.usable = False
                    raise MCPError(reply["transport_error"])
                if "id" not in reply:
                    continue  # server notification
                if reply["id"] != request_id:
                    self.usable = False
                    raise MCPError("MCP response id mismatch; refusing to use possibly stale results.")
                if "error" in reply:
                    error = reply["error"]
                    raise MCPError(f"MCP {method}: {error.get('message', error) if isinstance(error, dict) else error}")
                if "result" not in reply or not isinstance(reply["result"], dict):
                    raise MCPError("MCP response has no object result.")
                return reply["result"]

    def resolve_tool(self, name: str) -> str:
        if name in self.tools:
            return name
        # Old documentation used dotted tool names. Only accept an actually advertised alias.
        dotted = name.replace("_", ".")
        if dotted in self.tools:
            return dotted
        raise MCPError(f"Required tool {name} is absent. Use the DWSIM MCP version specified in the guide.")

    def call(self, tool_name: str, **arguments) -> dict:
        actual_name = self.resolve_tool(tool_name)
        result = self.request("tools/call", {"name": actual_name, "arguments": arguments})
        if result.get("isError"):
            raise MCPError(f"DWSIM tool {actual_name} failed: {result.get('content', result)}")
        if isinstance(result.get("structuredContent"), dict):
            payload = result["structuredContent"]
        else:
            texts = [c["text"] for c in result.get("content", [])
                     if isinstance(c, dict) and c.get("type") == "text" and isinstance(c.get("text"), str)]
            if len(texts) != 1:
                raise MCPError(f"DWSIM tool {actual_name} did not return one JSON text result.")
            try:
                payload = json.loads(texts[0])
            except json.JSONDecodeError as exc:
                raise MCPError(f"DWSIM tool {actual_name} returned invalid JSON.") from exc
        if not isinstance(payload, dict):
            raise MCPError(f"DWSIM tool {actual_name} returned a non-object result.")
        if payload.get("error") and not ("calculated" in payload or "ok" in payload):
            raise MCPError(f"DWSIM tool {actual_name}: {payload['error']}")
        return payload

    def close(self):
        process = self.process
        if process is not None:
            try:
                if process.stdin:
                    process.stdin.close()
            except (OSError, ValueError):
                pass
            try:
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                process.terminate()
                try:
                    process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=3)
            if self._reader:
                self._reader.join(timeout=1)
            if process.stdout:
                process.stdout.close()
            self.process = None
        for stream in (self._stderr, self._trace):
            if stream:
                stream.close()
        self._stderr = self._trace = None

    def __enter__(self):
        return self.start()

    def __exit__(self, exc_type, exc, tb):
        self.close()
