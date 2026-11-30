"""Opt in to the portable devenv profile in Prime's project-local home."""

import json
import os
import subprocess
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile

PROFILE = Path('/usr/local/share/devenv/prime')
PI = PROFILE / 'pi'
PRIME = '/opt/prime-agent/prime-agent'


def registered_servers(agent):
    # Prime 0.10.5's CLI treats malformed settings as empty, even for `mcp get`.
    # Read its user settings strictly so setup never mistakes corruption for absence.
    settings_file = agent / 'settings.json'
    try:
        settings = json.loads(settings_file.read_text(encoding='utf-8'))
    except FileNotFoundError:
        if settings_file.is_symlink():
            raise ValueError(f'Broken symlink: {settings_file}') from None
        return {}
    if not isinstance(settings, dict) or not isinstance(settings.get('mcpServers', {}), dict):
        raise TypeError(f'Invalid Prime MCP settings: {settings_file}')
    return settings.get('mcpServers', {})


def register_servers(servers, cwd, existing):
    # Only the image's trusted definitions, never .pi/mcp.json from a checkout.
    for name in ('context7', 'serena', 'playwright'):
        prefix = [PRIME, 'mcp']
        if name in existing:
            continue
        server = servers[name]
        if 'url' in server:
            args = ['--url', server['url']]
        else:
            env = [f'{key}={value}' for key, value in server.get('env', {}).items()]
            command = ['/usr/bin/env', *env] if env else []
            args = ['--cwd', str(cwd), '--', *command, server['command'], *server.get('args', [])]
        subprocess.run([*prefix, 'add', name, *args], check=True)


def render_rules(pi, profile):
    shared = (pi / 'AGENTS.md').read_text(encoding='utf-8').splitlines()
    lines = []
    if '# Token economy' in shared:
        lines.append('# Token economy')
        for line in shared[shared.index('# Token economy') + 1:]:
            if line.startswith('# '):
                break
            if not line.startswith('- Use scout '):
                lines.append(line)
    else:
        print('Pi token-economy section not found; installing Prime-specific rules only')
    lines.append((profile / 'AGENTS.md').read_text(encoding='utf-8'))
    return '\n'.join(lines)


def install_files(agent, pi, profile):
    skills = agent / 'skills'
    rules = agent / 'AGENTS.md'
    existing_rules = rules.exists() or rules.is_symlink()
    contents = None if existing_rules else render_rules(pi, profile)
    if not (profile / 'workspace-check/SKILL.md').is_file():
        raise ValueError('Missing bundled workspace-check skill')
    skills.mkdir(parents=True, exist_ok=True)
    for source in (pi / 'skills/ui-design', profile / 'workspace-check'):
        if not (source / 'SKILL.md').is_file():
            print(f'Optional Pi skill not in the image: {source.name}; use just build with your dotfiles')
            continue
        link = skills / source.name
        try:
            link.symlink_to(source, target_is_directory=True)
        except FileExistsError:
            pass
    if contents is None:
        print(f'Keeping existing {rules}')
        return
    # Publish only after the complete file is written and closed; link never replaces user rules.
    with NamedTemporaryFile(mode='w', encoding='utf-8', dir=agent, delete=False) as temp:
        staged = Path(temp.name)
        try:
            temp.write(contents)
            temp.close()
            os.link(staged, rules)
        except FileExistsError:
            print(f'Keeping existing {rules}')
        finally:
            staged.unlink()


def main():
    try:
        if os.environ.get('PRIME_AGENT_CODING_AGENT_DIR'):
            raise ValueError('unset PRIME_AGENT_CODING_AGENT_DIR before installing the devenv profile')
        servers = json.loads((PI / 'mcp.json').read_text(encoding='utf-8'))['mcpServers']
        agent = Path.home() / '.prime/agent'
        existing = registered_servers(agent)
        install_files(agent, PI, PROFILE)
        register_servers(servers, Path.cwd(), existing)
    except (OSError, ValueError, TypeError, KeyError, subprocess.CalledProcessError) as exc:
        print(f'Prime profile setup failed: {exc}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
