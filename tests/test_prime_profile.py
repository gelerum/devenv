import asyncio
import importlib.util
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
PROFILE = ROOT / 'prime'


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


setup = load('prime_setup', ROOT / 'scripts/prime_setup.py')
checks = load('workspace_check', PROFILE / 'workspace-check/src/workspace_check/__init__.py')


class PrimeProfileTests(unittest.TestCase):
    def test_custom_prime_home_is_rejected_before_install(self):
        with patch.dict(os.environ, {'PRIME_AGENT_CODING_AGENT_DIR': '/other/agent'}), \
                patch.object(setup, 'install_files') as install:
            self.assertEqual(setup.main(), 1)
            install.assert_not_called()

    def test_missing_rule_source_leaves_no_profile(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            agent, pi, profile = base / 'agent', base / 'pi', base / 'profile'
            pi.mkdir()
            (pi / 'AGENTS.md').write_text('# Token economy\n\n# Code intelligence and browser tools\n')
            with self.assertRaises(FileNotFoundError):
                setup.install_files(agent, pi, profile)
            self.assertFalse(agent.exists())

    def test_renamed_pi_heading_falls_back_to_prime_rules(self):
        with tempfile.TemporaryDirectory() as temp:
            pi = Path(temp)
            (pi / 'AGENTS.md').write_text('# Different heading\nA Pi-only rule.\n')
            rules = setup.render_rules(pi, PROFILE)
            self.assertIn('# Git commits', rules)
            self.assertNotIn('A Pi-only rule.', rules)

    def test_registration_keeps_existing_and_sets_cwd_and_env(self):
        servers = {
            'context7': {'url': 'https://mcp.context7.com/mcp'},
            'serena': {'command': '/opt/bin/serena'},
            'playwright': {'command': '/opt/bin/playwright', 'env': {'BROWSERS': '/opt/browser path'}},
        }
        with patch.object(setup.subprocess, 'run') as run:
            setup.register_servers(servers, Path('/workspace path'), {'context7': {}, 'SERENA': {}})
        commands = [item.args[0][2:] for item in run.call_args_list]
        self.assertEqual(commands, [
            ['add', 'serena', '--cwd', '/workspace path', '--', '/opt/bin/serena'],
            ['add', 'playwright', '--cwd', '/workspace path', '--', '/usr/bin/env',
             'BROWSERS=/opt/browser path', '/opt/bin/playwright'],
        ])

    def test_malformed_settings_are_not_treated_as_empty(self):
        with tempfile.TemporaryDirectory() as temp:
            agent = Path(temp)
            self.assertEqual(setup.registered_servers(agent), {})
            settings = agent / 'settings.json'
            for content in ('broken JSON', '[]', '{"mcpServers": []}'):
                settings.write_text(content)
                with self.assertRaises((ValueError, TypeError)):
                    setup.registered_servers(agent)
            settings.write_text('{"mcpServers": {"Serena": {}}}')
            self.assertEqual(setup.registered_servers(agent), {'Serena': {}})

    def test_initial_install_preserves_user_rules_and_links(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            agent, pi = base / 'agent', base / 'pi'
            design = pi / 'skills/ui-design'
            design.mkdir(parents=True)
            (design / 'SKILL.md').touch()
            (pi / 'AGENTS.md').write_text('# Token economy\nKeep responses concise.\n\n'
                                          '# Code intelligence and browser tools\nPi tool names only.\n')
            setup.install_files(agent, pi, PROFILE)
            rules = agent / 'AGENTS.md'
            self.assertIn('Keep responses concise.', rules.read_text())
            self.assertNotIn('Pi tool names only.', rules.read_text())
            self.assertEqual((agent / 'skills/ui-design').resolve(), design)
            self.assertEqual((agent / 'skills/workspace-check').resolve(), PROFILE / 'workspace-check')
            rules.write_text('my existing rules')
            (pi / 'AGENTS.md').unlink()
            setup.install_files(agent, pi, PROFILE)
            self.assertEqual(rules.read_text(), 'my existing rules')


class WorkspaceCheckTests(unittest.TestCase):
    def test_dispatch_and_diagnostics(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            for filename in ('a.py', 'b.nix'):
                (base / filename).touch()
            results = [
                subprocess.CompletedProcess([], 1, 'Ruff diagnostic', ''),
                subprocess.CompletedProcess([], 0, '', 'bad statix.toml'),
                subprocess.CompletedProcess([], 1, 'Deadnix diagnostic', ''),
            ]
            with patch.object(checks.subprocess, 'run', side_effect=results) as run:
                report = asyncio.run(checks.run(['a.py', 'b.nix'], root=temp))
            commands = [item.args[0] for item in run.call_args_list]
            self.assertEqual([cmd[0] for cmd in commands], ['devenv-ruff', 'statix', 'deadnix'])
            self.assertIn('--no-fix', commands[0])
            self.assertIn('--fail', commands[2])
            self.assertIn('exit 1\nRuff diagnostic', report)
            self.assertIn('check error\nbad statix.toml', report)
            self.assertIn('exit 1\nDeadnix diagnostic', report)

    @unittest.skipUnless(shutil.which('devenv-ruff'), 'requires the image Ruff wrapper')
    def test_report_only_even_with_fix_only_in_ruff_config(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            (base / 'ruff.toml').write_text('fix-only = true\n')
            source = base / 'a.py'
            content = b'import os\n'
            source.write_bytes(content)
            report = asyncio.run(checks.run(['a.py'], root=temp))
            self.assertIn('F401', report)
            self.assertEqual(source.read_bytes(), content)
            self.assertFalse((base / '.ruff_cache').exists())

    def test_validates_all_paths_before_invoking_any_tool(self):
        with tempfile.TemporaryDirectory() as workspace, tempfile.TemporaryDirectory() as outside:
            (Path(workspace) / 'ok.py').touch()
            target = Path(outside) / 'other.py'
            target.touch()
            (Path(workspace) / 'link.py').symlink_to(target)
            with patch.object(checks.subprocess, 'run') as run:
                with self.assertRaises(ValueError):
                    asyncio.run(checks.run(['ok.py', 'link.py'], root=workspace))
                with self.assertRaisesRegex(ValueError, 'missing.py'):
                    asyncio.run(checks.run(['ok.py', 'missing.py'], root=workspace))
                run.assert_not_called()

    def test_failed_format_does_not_run_lint(self):
        with tempfile.TemporaryDirectory() as temp:
            (Path(temp) / 'a.py').touch()
            with patch.object(checks.subprocess, 'run', return_value=subprocess.CompletedProcess(
                [], 2, '', 'format failed',
            )) as run:
                report = asyncio.run(checks.run(['a.py'], root=temp, format_python=True))
                run.assert_called_once()
            self.assertIn('exit 2\nformat failed', report)
            with patch.object(checks.subprocess, 'run', side_effect=subprocess.TimeoutExpired('ruff', 10)) as run:
                report = asyncio.run(checks.run(['a.py'], root=temp, format_python=True))
                run.assert_called_once()
            self.assertIn('TimeoutExpired', report)
