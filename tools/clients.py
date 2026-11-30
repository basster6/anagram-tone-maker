"""
Register the MCP server with the AI apps on this computer, so nobody has to edit
their config files by hand.

    python3 tools/cli.py connect                        # which apps are found and connected
    python3 tools/cli.py connect claude-desktop codex   # connect these
    python3 tools/cli.py connect --all                  # every app that is installed
    python3 tools/cli.py connect --remove cursor        # disconnect

The entry runs tools/mcp_server.py with the Python that runs this command, so run
it from the environment the server should use.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NAME = "anagram-tone-maker"
HOME = Path.home()


def server_entry() -> dict:
    return {"command": sys.executable, "args": [str(ROOT / "tools" / "mcp_server.py")]}


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


class Client:
    key = label = after = ""

    def config(self) -> Path:
        raise NotImplementedError

    def installed(self) -> bool:
        return self.config().parent.is_dir()

    def connected(self) -> bool:
        raise NotImplementedError

    def connect(self) -> None:
        raise NotImplementedError

    def disconnect(self) -> None:
        raise NotImplementedError


class JsonClient(Client):
    """Apps that list their servers under "mcpServers" in a JSON file."""

    def __init__(self, key: str, label: str, config: Path, after: str, probes: tuple[str, ...] = ()) -> None:
        self.key, self.label, self._config, self.after = key, label, config, after
        self.probes = probes   # 설정 폴더가 아직 없을 때 설치 여부를 판단할 glob 패턴

    def config(self) -> Path:
        return self._config

    def installed(self) -> bool:
        return super().installed() or any(any(HOME.glob(p)) for p in self.probes)

    def _read(self) -> dict:
        path = self.config()
        text = path.read_text(encoding="utf-8") if path.exists() else ""
        if not text.strip():
            return {}
        try:
            return json.loads(text)
        except json.JSONDecodeError as exc:
            raise RuntimeError(f"{path} is not valid JSON ({exc}); fix or delete it first") from None

    def connected(self) -> bool:
        return NAME in self._read().get("mcpServers", {})

    def connect(self) -> None:
        data = self._read()
        data.setdefault("mcpServers", {})[NAME] = server_entry()
        _write(self.config(), json.dumps(data, indent=2, ensure_ascii=False) + "\n")

    def disconnect(self) -> None:
        data = self._read()
        if data.get("mcpServers", {}).pop(NAME, None) is not None:
            _write(self.config(), json.dumps(data, indent=2, ensure_ascii=False) + "\n")


class CodexClient(Client):
    """The Codex app and Codex CLI share ~/.codex/config.toml."""

    key, label = "codex", "Codex"
    after = "Restart the Codex app or Codex CLI."
    HEADER = re.compile(rf'^\s*\[mcp_servers\.(?:"{NAME}"|{NAME})(?:\.[^\]]*)?\]\s*$')

    def config(self) -> Path:
        return Path(os.environ.get("CODEX_HOME") or HOME / ".codex") / "config.toml"

    def installed(self) -> bool:
        return self.config().parent.is_dir() or Path("/Applications/Codex.app").exists()

    def _lines(self) -> list[str]:
        path = self.config()
        return path.read_text(encoding="utf-8").splitlines() if path.exists() else []

    def _without(self) -> str:
        kept, skip = [], False
        for line in self._lines():
            if line.lstrip().startswith("["):
                skip = bool(self.HEADER.match(line))
            if not skip:
                kept.append(line)
        return "\n".join(kept).rstrip()

    def connected(self) -> bool:
        return any(self.HEADER.match(line) for line in self._lines())

    def connect(self) -> None:
        entry, rest = server_entry(), self._without()
        block = (f"[mcp_servers.{NAME}]\n"
                 f"command = {json.dumps(entry['command'], ensure_ascii=False)}\n"
                 f"args = {json.dumps(entry['args'], ensure_ascii=False)}\n")
        _write(self.config(), (rest + "\n\n" if rest else "") + block)

    def disconnect(self) -> None:
        if self.connected():
            rest = self._without()
            _write(self.config(), rest + "\n" if rest else "")


class ClaudeCodeClient(Client):
    """Claude Code owns ~/.claude.json and rewrites it while it runs, so go through its CLI."""

    key, label = "claude-code", "Claude Code"
    after = "Start a new Claude Code session."

    def _bin(self) -> str | None:
        found = shutil.which("claude")
        if found:
            return found
        for path in (HOME / ".local/bin/claude", HOME / ".claude/local/claude",
                     Path("/opt/homebrew/bin/claude"), Path("/usr/local/bin/claude")):
            if path.exists():
                return str(path)
        return None

    def config(self) -> Path:
        return Path(os.environ.get("CLAUDE_CONFIG_DIR") or HOME) / ".claude.json"

    def installed(self) -> bool:
        return self._bin() is not None

    def connected(self) -> bool:
        try:
            return NAME in json.loads(self.config().read_text(encoding="utf-8")).get("mcpServers", {})
        except (OSError, json.JSONDecodeError):
            return False

    def _run(self, *args: str, check: bool = True) -> None:
        if not self._bin():
            raise RuntimeError("Claude Code is not installed")
        done = subprocess.run([self._bin(), "mcp", *args], capture_output=True, text=True, timeout=60)
        if check and done.returncode:
            raise RuntimeError((done.stderr or done.stdout).strip() or f"claude mcp {args[0]} failed")

    def connect(self) -> None:
        self._run("remove", "--scope", "user", NAME, check=False)
        entry = server_entry()
        self._run("add", "--scope", "user", NAME, "--", entry["command"], *entry["args"])

    def disconnect(self) -> None:
        self._run("remove", "--scope", "user", NAME, check=False)


def _claude_desktop_dir() -> Path:
    if sys.platform == "win32":
        # MSIX 설치본은 AppData 가 패키지 폴더로 가상화되어 그쪽 설정 파일을 읽음
        local = Path(os.environ.get("LOCALAPPDATA") or HOME / "AppData/Local")
        for pkg in sorted(local.glob("Packages/Claude_*")):
            return pkg / "LocalCache/Roaming/Claude"
        return Path(os.environ.get("APPDATA") or HOME / "AppData/Roaming") / "Claude"
    if sys.platform == "darwin":
        return HOME / "Library/Application Support/Claude"
    return HOME / ".config/Claude"


CLIENTS: list[Client] = [
    JsonClient("claude-desktop", "Claude Desktop", _claude_desktop_dir() / "claude_desktop_config.json",
               "Quit Claude Desktop completely and open it again."),
    CodexClient(),
    ClaudeCodeClient(),
    # Antigravity CLI, IDE, 데스크톱 앱이 같은 파일을 읽음
    JsonClient("antigravity", "Antigravity", HOME / ".gemini/config/mcp_config.json",
               "Reload it with /mcp in Antigravity CLI, or restart the server under MCP in the app.",
               (".gemini/antigravity*",)),
    JsonClient("gemini", "Gemini CLI", HOME / ".gemini/settings.json", "Start a new Gemini CLI session."),
    JsonClient("cursor", "Cursor", HOME / ".cursor/mcp.json", "Cursor picks it up in Settings > MCP."),
    JsonClient("lmstudio", "LM Studio", HOME / ".lmstudio/mcp.json", "Restart LM Studio."),
]


def status() -> list[dict]:
    rows = []
    for c in CLIENTS:
        row = {"key": c.key, "label": c.label, "installed": c.installed(), "config": str(c.config())}
        try:
            row["connected"] = c.connected()
        except RuntimeError as exc:
            row["connected"], row["error"] = False, str(exc)
        rows.append(row)
    return rows


def run(args: list[str]) -> int:
    remove = "--remove" in args
    keys = [a for a in args if not a.startswith("--")]
    by_key = {c.key: c for c in CLIENTS}
    if "--all" in args:
        keys = [c.key for c in CLIENTS if c.installed()]
    if not keys:
        for row in status():
            state = "connected" if row["connected"] else "found" if row["installed"] else "not installed"
            print(f"  {row['key']:<15} {row['label']:<16} {state}" + (f"  ({row['error']})" if "error" in row else ""))
        print("\nConnect with: python3 tools/cli.py connect <app> [<app> ...]  (or --all)")
        return 0
    unknown = [k for k in keys if k not in by_key]
    if unknown:
        print(f"Unknown app(s): {', '.join(unknown)}. Choose from: {', '.join(by_key)}")
        return 2
    failed = 0
    for key in keys:
        c = by_key[key]
        try:
            (c.disconnect if remove else c.connect)()
        except (RuntimeError, OSError, subprocess.SubprocessError) as exc:
            failed += 1
            print(f"{c.label}: {exc}")
            continue
        print(f"{c.label}: {'disconnected' if remove else 'connected'}. {c.after}")
    return 1 if failed else 0
