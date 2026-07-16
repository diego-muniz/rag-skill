from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Protocol

import jsonschema


class ProviderUnavailable(Exception):
    pass


class ProviderCallError(Exception):
    pass


class LLMProvider(Protocol):
    name: str
    model: str | None

    def available(self) -> bool: ...

    def complete(self, prompt: str, call_dir: Path, expect: Path, schema: dict) -> dict: ...


class CopilotCLIProvider:
    name = "copilot-cli"

    def __init__(self, model: str | None = None, timeout: float | None = None,
                 binary: str = "copilot") -> None:
        self.model = model
        self.binary = binary
        env_timeout = os.environ.get("RAGSKILL_LLM_TIMEOUT")
        self.timeout = timeout if timeout is not None else (
            float(env_timeout) if env_timeout else 180.0)

    def available(self) -> bool:
        try:
            proc = subprocess.run([self.binary, "--version"], capture_output=True,
                                  timeout=10, stdin=subprocess.DEVNULL)
            return proc.returncode == 0
        except (FileNotFoundError, subprocess.SubprocessError, OSError):
            return False

    def complete(self, prompt: str, call_dir: Path, expect: Path, schema: dict) -> dict:
        call_dir.mkdir(parents=True, exist_ok=True)
        cmd = [self.binary, "-p", prompt, "-s", "--no-ask-user",
               "--add-dir", str(call_dir), "--allow-tool", "write"]
        if self.model:
            cmd += ["--model", self.model]
        try:
            proc = subprocess.run(cmd, cwd=call_dir, capture_output=True,
                                  stdin=subprocess.DEVNULL, timeout=self.timeout)
        except subprocess.TimeoutExpired as exc:
            raise ProviderCallError(f"timeout after {self.timeout}s") from exc
        except (FileNotFoundError, OSError) as exc:
            raise ProviderCallError(str(exc)) from exc
        if proc.returncode != 0:
            stderr = proc.stderr.decode(errors="replace")[-500:]
            raise ProviderCallError(f"exit {proc.returncode}: {stderr}")
        if not expect.exists():
            raise ProviderCallError(f"expected output file not written: {expect.name}")
        try:
            data = json.loads(expect.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise ProviderCallError(f"invalid JSON in {expect.name}: {exc}") from exc
        try:
            jsonschema.validate(data, schema)
        except jsonschema.ValidationError as exc:
            raise ProviderCallError(f"schema violation: {exc.message}") from exc
        return data
