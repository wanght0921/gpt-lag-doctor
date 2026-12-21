"""Locate bundled browser helper scripts and provide stdlib clipboard helpers."""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path
from urllib.parse import quote

SCRIPT_FILES = {
    "probe": "probe.js",
    "lite": "lite-mode.js",
    "userscript": "chatgpt-lite-mode.user.js",
    "usercss": "lite-mode.user.css",
}


def resolve_script_path(kind: str) -> Path:
    filename = SCRIPT_FILES[kind]
    pkg_dir = Path(__file__).resolve().parent
    candidates = [
        pkg_dir.parent / "browser" / filename,
        pkg_dir / "_assets" / filename,
    ]
    for path in candidates:
        if path.is_file():
            return path
    raise FileNotFoundError(f"找不到浏览器脚本：{filename}")


def load_script(kind: str) -> str:
    return resolve_script_path(kind).read_text(encoding="utf-8")


def build_bookmarklet(kind: str = "lite") -> str:
    """Return a single-line javascript: bookmarklet URI for toggling lite-mode."""
    if kind != "lite":
        raise ValueError("目前仅 lite 脚本支持生成书签脚本（--bookmarklet）")
    source = load_script(kind)
    stripped = re.sub(r"/\*.*?\*/", "", source, flags=re.S)
    compact = re.sub(r"\s+", " ", stripped).strip()
    return "javascript:" + quote(compact, safe="();,='\"[]{}:+-*/<>!?.&|_$^`~")


def _run_cmd(cmd: list[str], *, input_text: str | None = None) -> tuple[bool, str]:
    try:
        proc = subprocess.run(
            cmd,
            input=input_text,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return False, str(exc)
    if proc.returncode != 0:
        return False, (proc.stderr or proc.stdout).strip()
    return True, proc.stdout


def read_clipboard() -> str:
    """Read plain text from the system clipboard using OS tools (no third-party deps)."""
    if sys.platform == "win32":
        candidates = [["powershell", "-NoProfile", "-Command", "Get-Clipboard -Raw"]]
    elif sys.platform == "darwin":
        candidates = [["pbpaste"]]
    else:
        candidates = []
        if shutil.which("wl-paste"):
            candidates.append(["wl-paste", "--no-newline"])
        if shutil.which("xclip"):
            candidates.append(["xclip", "-selection", "clipboard", "-o"])
        if shutil.which("xsel"):
            candidates.append(["xsel", "--clipboard", "--output"])

    if not candidates:
        raise RuntimeError("当前环境未找到可用的剪贴板工具（如 pbcopy/wl-paste/xclip），请改用 --browser-report 文件或 -")

    last_err = ""
    for cmd in candidates:
        ok, out = _run_cmd(cmd)
        if ok:
            return out
        last_err = out
    raise RuntimeError(f"读取剪贴板失败：{last_err or '未知错误'}")


def write_clipboard(text: str) -> None:
    """Write plain text to the system clipboard using OS tools (no third-party deps)."""
    if sys.platform == "win32":
        candidates = [
            ["powershell", "-NoProfile", "-Command", "[Console]::InputEncoding=[Text.Encoding]::UTF8; $input | Out-String -NoNewline | Set-Clipboard"]
        ]
    elif sys.platform == "darwin":
        candidates = [["pbcopy"]]
    else:
        candidates = []
        if shutil.which("wl-copy"):
            candidates.append(["wl-copy"])
        if shutil.which("xclip"):
            candidates.append(["xclip", "-selection", "clipboard"])
        if shutil.which("xsel"):
            candidates.append(["xsel", "--clipboard", "--input"])

    if not candidates:
        raise RuntimeError("当前环境未找到可用的剪贴板工具（如 pbcopy/wl-copy/xclip）")

    last_err = ""
    for cmd in candidates:
        ok, out = _run_cmd(cmd, input_text=text)
        if ok:
            return
        last_err = out
    raise RuntimeError(f"写入剪贴板失败：{last_err or '未知错误'}")
