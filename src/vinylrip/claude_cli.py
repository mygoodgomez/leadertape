"""Judgement calls go to Claude through `claude -p` (Claude Code's print mode), which uses your Claude subscription."""

import json
import shutil
import subprocess
import tempfile
from pathlib import Path

from . import VinylripError

PROMPTS = Path(__file__).parent / "prompts"
DEFAULT_MODEL = "opus"
TIMEOUT_SECONDS = 15 * 60


class ClaudeError(VinylripError):
    pass


def ask(
    prompt_name: str,
    task: str,
    schema: dict,
    *,
    model: str,
    files: list[Path] = (),
    tools: list[str] = (),
) -> dict:
    """Run one prompt and return the JSON object Claude produced, validated against `schema`.

    `files` are copied into an empty working folder so Claude can Read them by name.
    `tools` are the only tools it gets (e.g. Read, WebSearch, WebFetch).
    """
    system_prompt = PROMPTS / f"{prompt_name}.md"
    cmd = [
        "claude", "-p",
        "--model", model,
        "--system-prompt-file", str(system_prompt),
        "--tools", ",".join(tools),
        *(["--allowedTools", ",".join(tools)] if tools else []),
        "--output-format", "json",
        "--json-schema", json.dumps(schema),
        # No MCP servers, skills, settings, project CLAUDE.md or saved session.
        "--strict-mcp-config",
        "--disable-slash-commands",
        "--setting-sources", "",
        "--no-session-persistence",
    ]
    with tempfile.TemporaryDirectory(prefix="vinylrip-") as cwd:
        for f in files:
            shutil.copy2(f, Path(cwd) / f.name)
        try:
            proc = subprocess.run(
                cmd, input=task, capture_output=True, text=True, cwd=cwd, timeout=TIMEOUT_SECONDS,
            )
        except FileNotFoundError as e:
            raise ClaudeError("The `claude` CLI isn't on your PATH. Install Claude Code and log in.") from e
        except subprocess.TimeoutExpired as e:
            raise ClaudeError(f"claude didn't finish within {TIMEOUT_SECONDS // 60} minutes ({prompt_name}).") from e

    try:
        out = json.loads(proc.stdout)
    except json.JSONDecodeError:
        detail = (proc.stderr.strip() or proc.stdout.strip())[-1000:]
        raise ClaudeError(f"claude exited with code {proc.returncode} ({prompt_name}): {detail}") from None
    result = out.get("structured_output")
    if out.get("is_error") or not isinstance(result, dict):
        detail = str(out.get("result") or out.get("subtype") or "no structured output")[:1000]
        raise ClaudeError(f"claude didn't return a usable answer ({prompt_name}), perhaps a usage limit. It said: {detail}")
    return result
