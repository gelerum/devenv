"""Explicit checks for changed files; no shell or implicit formatting."""

import asyncio
import subprocess
from pathlib import Path

PYTHON = {'.py', '.pyi'}
SUPPORTED = PYTHON | {'.ipynb', '.nix'}


def check_commands(path, format_python=False):
    if path.suffix == '.nix':
        return [['statix', 'check', '--format', 'errfmt', str(path)], ['deadnix', '--fail', str(path)]]
    commands = [['devenv-ruff', 'check', '--no-fix', '--no-fix-only', '--no-cache', '--', str(path)]]
    if format_python:
        commands.insert(0, ['devenv-ruff', 'format', '--no-cache', '--', str(path)])
    return commands


async def run(paths: list[str], *, root: str = '.', format_python: bool = False) -> str:
    """Run Ruff or Nix checks. Format only one Python source file when requested."""
    return await asyncio.to_thread(_run, paths, root, format_python)


def _resolve(path: Path) -> Path:
    try:
        return path.resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        raise ValueError(f'Cannot resolve path: {path}') from exc


def _run(paths: list[str], root: str, format_python: bool) -> str:
    base = _resolve(Path(root))
    if not base.is_dir() or not 1 <= len(paths) <= 12:
        raise ValueError('Choose a workspace directory and between 1 and 12 paths')
    files = [_resolve(base / item) for item in paths]
    for path in files:
        if not path.is_relative_to(base) or not path.is_file() or path.suffix not in SUPPORTED:
            raise ValueError(f'Not a supported file within workspace: {path}')
    if format_python and (len(files) != 1 or files[0].suffix not in PYTHON):
        raise ValueError('Formatting requires exactly one .py or .pyi file')

    reports = []
    for path in files:
        for cmd in check_commands(path, format_python):
            label = f'{" ".join(cmd[:-1])} {path.relative_to(base)}'
            try:
                result = subprocess.run(cmd, cwd=base, capture_output=True, text=True,
                                        errors='replace', timeout=10, check=False)
            except (OSError, subprocess.TimeoutExpired) as exc:
                reports.append(f'{label}: could not complete check ({type(exc).__name__})')
                if cmd[1] == 'format':
                    break
                continue
            output = '\n'.join(part.strip() for part in (result.stdout, result.stderr) if part.strip())
            status = 'check error' if cmd[0] == 'statix' and result.stderr.strip() else f'exit {result.returncode}'
            if len(output) > 4000:
                output = output[:4000] + '\n[diagnostics truncated]'
            reports.append(f'{label}: {status}\n{output}'.rstrip())
            if cmd[1] == 'format' and result.returncode:
                break
    return '\n\n'.join(reports)
