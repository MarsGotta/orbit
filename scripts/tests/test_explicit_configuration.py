"""Public builds and deployment scripts require explicit infrastructure."""

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import textwrap
import tomllib
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]


class InfrastructureTests(unittest.TestCase):
    def harness(self):
        path = ROOT / "scripts/e2e-mac/isolated_hub.py"
        spec = importlib.util.spec_from_file_location("isolated_hub_fixture", path)
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        self.addCleanup(sys.modules.pop, spec.name, None)
        spec.loader.exec_module(module)
        return module

    def test_hub_script_configuration_refuses_a_missing_base_before_any_effect(self):
        for variables, missing in (
            ({}, "ORBIT_HUB_BASE"),
            ({"ORBIT_HUB_BASE": "/fixture"}, "ORBIT_DEIMOS_PROFILE"),
        ):
            with self.subTest(missing=missing):
                result = subprocess.run(
                    [
                        "bash",
                        "-c",
                        'source "$1"; printf allowed',
                        "bash",
                        str(ROOT / "scripts/hub/lib.sh"),
                    ],
                    env={"PATH": "/usr/bin:/bin", "HOME": "/nonexistent", **variables},
                    text=True,
                    capture_output=True,
                    timeout=10,
                    check=False,
                )
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(missing, result.stderr)
                self.assertEqual(result.stdout, "")

    def test_installers_refuse_a_missing_origin_before_any_effect(self):
        for name in ("scripts/release/install.sh", "scripts/release/install-on-mac.sh"):
            with self.subTest(script=name), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                home, tools = root / "home", root / "bin"
                home.mkdir()
                tools.mkdir()
                # Even the old fallback on a Mac cannot use its network or processes.
                for tool, body in (("uname", "printf 'Linux\\n'"), ("curl", "exit 73")):
                    executable = tools / tool
                    executable.write_text(f"#!/bin/sh\n{body}\n")
                    executable.chmod(0o700)
                result = subprocess.run(
                    ["bash", str(ROOT / name)],
                    env={"PATH": f"{tools}:/usr/bin:/bin", "HOME": str(home)},
                    text=True,
                    capture_output=True,
                    timeout=10,
                    check=False,
                )
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("ORBIT_INSTALL_BASE", result.stderr)
                self.assertEqual(list(home.iterdir()), [])

    def test_symbol_upload_requires_organization_and_project(self):
        with tempfile.TemporaryDirectory() as folder:
            symbols = Path(folder) / "1.0.0/orbit-desktop.dSYM.zip"
            symbols.parent.mkdir()
            symbols.touch()
            for extra, missing in (
                ({}, "SENTRY_ORG"),
                ({"SENTRY_ORG": "example-org"}, "SENTRY_PROJECT"),
            ):
                with self.subTest(missing=missing):
                    result = subprocess.run(
                        [
                            "bash",
                            str(ROOT / "scripts/release/upload-symbols.sh"),
                            "1.0.0",
                        ],
                        env={
                            "PATH": "/usr/bin:/bin",
                            "ORBIT_RELEASE_DIR": folder,
                            **extra,
                        },
                        text=True,
                        capture_output=True,
                        timeout=10,
                        check=False,
                    )
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn(missing, result.stderr)

            tools = Path(folder) / "bin"
            tools.mkdir()
            sentry = tools / "sentry"
            sentry.write_text('#!/bin/sh\nprintf "%s\\n" "$SENTRY_ORG" "$SENTRY_PROJECT" "$@"\n')
            sentry.chmod(0o700)
            configured = subprocess.run(
                ["bash", str(ROOT / "scripts/release/upload-symbols.sh"), "1.0.0"],
                env={
                    "PATH": f"{tools}:/usr/bin:/bin",
                    "ORBIT_RELEASE_DIR": folder,
                    "SENTRY_ORG": "example-org",
                    "SENTRY_PROJECT": "example-project",
                },
                text=True,
                capture_output=True,
                timeout=10,
                check=False,
            )
            self.assertEqual(configured.returncode, 0, configured.stderr)
            self.assertEqual(
                configured.stdout.splitlines(),
                [
                    "example-org",
                    "example-project",
                    "debug-files",
                    "upload",
                    "--type",
                    "dsym",
                    "--wait",
                    str(symbols),
                ],
            )

    def read_harness_ai(self, module, paths):
        # The launcher supplies the real child's environment. Replace catalogue
        # discovery at the network boundary so even a hardcoded URL is safe to test.
        with patch.object(module, "Process") as spawn:
            module.start_hub(paths, "127.0.0.1", 8710, paths.base / "hub.log", None)
        _, _, _, environment = spawn.call_args.args
        result = subprocess.run(
            [
                str(module.PYTHON),
                "-B",
                "-c",
                textwrap.dedent("""\
                    import asyncio
                    import json
                    import sys
                    from contextlib import closing
                    from pathlib import Path
                    from unittest.mock import patch

                    import isolated_hub
                    from orbit_hub.ai.registry import Registry
                    from orbit_hub.config import Settings
                    from orbit_hub.storage import Store, initialize

                    async def catalogue(provider, _key):
                        if provider.models is None:
                            return [{"id": "explicit-anthropic", "capabilities": ["text"]}]
                        return [model.model_dump() for model in provider.models]

                    settings = Settings.load(Path(sys.argv[1]))
                    initialize(settings.data_dir, settings.key_file)
                    with (
                        patch("socket.getaddrinfo", side_effect=AssertionError("DNS lookup")),
                        patch("socket.socket.connect", side_effect=AssertionError("network call")),
                        patch("orbit_hub.ai.discovery.discover", side_effect=catalogue),
                    ):
                        asyncio.run(isolated_hub.configure_ai(settings))
                    with closing(Store(settings.data_dir, settings.key_file)) as store:
                        print(json.dumps(Registry(store, settings).public()))
                    """),
                str(paths.config),
            ],
            env={**environment, "PYTHONPATH": str(ROOT / "scripts/e2e-mac")},
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def assert_harness_ai(self, settings, environment):
        providers = {provider["id"]: provider for provider in settings["providers"]}
        choices = {function["id"]: function for function in settings["functions"]}
        for function, prefix, url in (
            ("meeting_transcription", "WHISPER", "https://transcriber.example.test/v1"),
            ("listening", "WHISPER", "https://transcriber.example.test/v1"),
            ("meeting_notes", "PROCESSING", "https://model.example.test/v1"),
            ("vault", "PROCESSING", "https://model.example.test/v1"),
        ):
            with self.subTest(function=function):
                choice = choices[function]
                self.assertEqual(
                    choice["model"], environment[f"ORBIT_TEST_{prefix}_MODEL"]
                )
                self.assertEqual(providers[choice["provider_id"]]["base_url"], url)
        self.assertTrue(providers[choices["meeting_notes"]["provider_id"]]["key_configured"])
        voice = next(
            voice
            for voice in settings["voices"]
            if voice["id"] == settings["default_voice_id"]
        )
        self.assertEqual(voice["model"], environment["ORBIT_TEST_SPEECH_MODEL"])
        self.assertEqual(voice["voice"], environment["ORBIT_TEST_SPEECH_VOICE"])
        self.assertEqual(
            providers[voice["provider_id"]]["base_url"],
            environment["ORBIT_TEST_SPEECH_URL"],
        )

    def test_real_harness_requires_provider_configuration_but_dry_run_is_isolated(self):
        module = self.harness()
        with tempfile.TemporaryDirectory() as directory:
            paths = module.Paths(Path(directory))
            key = paths.secrets / "processing.key"
            module.write_private(key, b"synthetic-model-token")
            environment = {
                "ORBIT_TEST_WHISPER_URL": "https://transcriber.example.test",
                "ORBIT_TEST_WHISPER_MODEL": "explicit-transcriber",
                "ORBIT_TEST_PROCESSING_KIND": "api",
                "ORBIT_TEST_PROCESSING_URL": "https://model.example.test/v1/chat/completions",
                "ORBIT_TEST_PROCESSING_MODEL": "explicit-processor",
                "ORBIT_TEST_PROCESSING_KEY_FILE": str(key),
                "ORBIT_TEST_SPEECH_URL": "https://speech.example.test/v1",
                "ORBIT_TEST_SPEECH_MODEL": "explicit-speech",
                "ORBIT_TEST_SPEECH_VOICE": "explicit-narrator",
                "ORBIT_TEST_HERMES_PROFILE": "fixture-assistant",
                "ORBIT_DIARIZATION_PYTHON": "/fixture/python",
                "ORBIT_DIARIZATION_BUNDLE": "/fixture/bundle",
                "ORBIT_DIARIZATION_GPU_LOCK": "/fixture/inference.lock",
            }
            for missing in environment:
                with (
                    self.subTest(missing=missing),
                    patch.dict(os.environ, environment, clear=True),
                ):
                    del os.environ[missing]
                    with self.assertRaisesRegex(RuntimeError, missing):
                        module.config_text(paths, "127.0.0.1", 8653)
            with patch.dict(os.environ, environment, clear=True):
                config_text = module.config_text(paths, "127.0.0.1", 8653)
                config = tomllib.loads(config_text)
                self.assertNotIn("hermes_ws_auth", config)
                self.assertNotIn("processing", config)
                self.assertNotIn(str(key), config_text)
                self.assertEqual(
                    config["meeting_transcription"]["endpoint"],
                    environment["ORBIT_TEST_WHISPER_URL"],
                )
                self.assertEqual(
                    config["meeting_transcription"]["model"],
                    environment["ORBIT_TEST_WHISPER_MODEL"],
                )
                self.assertEqual(
                    config["diarization"],
                    {
                        "python": environment["ORBIT_DIARIZATION_PYTHON"],
                        "bundle": environment["ORBIT_DIARIZATION_BUNDLE"],
                        "gpu_lock": environment["ORBIT_DIARIZATION_GPU_LOCK"],
                    },
                )
                self.assertEqual(
                    config["profile"], environment["ORBIT_TEST_HERMES_PROFILE"]
                )
                paths.config.write_text(config_text, encoding="utf-8")
                self.assert_harness_ai(self.read_harness_ai(module, paths), environment)
            with (
                self.subTest(kind="anthropic"),
                patch.dict(os.environ, environment, clear=True),
            ):
                os.environ["ORBIT_TEST_PROCESSING_KIND"] = "anthropic"
                os.environ["ORBIT_TEST_PROCESSING_MODEL"] = "explicit-anthropic"
                del os.environ["ORBIT_TEST_PROCESSING_URL"]
                anthropic = module.Paths(Path(directory) / "anthropic")
                anthropic.base.mkdir()
                anthropic.config.write_text(
                    module.config_text(anthropic, "127.0.0.1", 8653), encoding="utf-8"
                )
                settings = self.read_harness_ai(module, anthropic)
                provider = next(p for p in settings["providers"] if p["id"] == "anthropic")
                self.assertEqual(provider["kind"], "anthropic")
                self.assertEqual(provider["base_url"], "https://api.anthropic.com/v1")
                self.assertTrue(provider["key_configured"])
                choices = {function["id"]: function for function in settings["functions"]}
                for function in ("meeting_notes", "vault"):
                    self.assertEqual(choices[function]["provider_id"], "anthropic")
                    self.assertEqual(choices[function]["model"], "explicit-anthropic")
        with patch.dict(
            os.environ, {"HOME": "/nonexistent", "PATH": "/usr/bin:/bin"}, clear=True
        ):
            config = tomllib.loads(
                module.config_text(
                    module.Paths(Path("/fixture")),
                    "127.0.0.1",
                    8653,
                    {
                        "ORBIT_TEST_WHISPER_URL": "http://127.0.0.1:1234",
                        "ORBIT_TEST_WHISPER_MODEL": "fixture-transcriber",
                        "ORBIT_TEST_PROCESSING_KIND": "api",
                        "ORBIT_TEST_PROCESSING_URL": "http://127.0.0.1:1235/v1",
                        "ORBIT_TEST_PROCESSING_MODEL": "fixture-processor",
                        "ORBIT_TEST_PROCESSING_KEY_FILE": "/fixture/model.key",
                        "ORBIT_TEST_SPEECH_URL": "http://127.0.0.1:1236/v1",
                        "ORBIT_TEST_SPEECH_MODEL": "fixture-speech",
                        "ORBIT_TEST_SPEECH_VOICE": "fixture-narrator",
                    },
                )
            )
            self.assertNotIn("diarization", config)
            self.assertEqual(
                config["meeting_transcription"]["endpoint"], "http://127.0.0.1:1234"
            )
            self.assertEqual(
                config["meeting_transcription"]["model"], "fixture-transcriber"
            )
            with self.assertRaisesRegex(RuntimeError, "ORBIT_TEST_HERMES_TOKEN_ENV"):
                module.start_hermes(
                    module.Paths(Path("/fixture")), 8653, Path("/fixture/log")
                )

    def test_systemd_unit_requires_paths_and_renders_the_selected_release(self):
        script = ROOT / "scripts/hub/render-unit.sh"
        for variables, missing in (
            ({}, "ORBIT_HUB_BASE"),
            ({"ORBIT_HUB_BASE": "/opt/sample-hub"}, "ORBIT_HUB_CONFIG"),
            (
                {
                    "ORBIT_HUB_BASE": "/opt/sample-hub",
                    "ORBIT_HUB_CONFIG": "/opt/sample-config/hub.toml",
                },
                "ORBIT_HUB_ENV_FILE",
            ),
        ):
            with self.subTest(missing=missing):
                result = subprocess.run(
                    ["bash", str(script)],
                    env={"PATH": "/usr/bin:/bin", **variables},
                    capture_output=True,
                    text=True,
                    timeout=10,
                    check=False,
                )
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(missing, result.stderr)
        result = subprocess.run(
            ["bash", str(script)],
            env={
                "PATH": "/usr/bin:/bin",
                "ORBIT_HUB_BASE": "/opt/sample-hub",
                "ORBIT_HUB_CONFIG": "/opt/sample-config/hub.toml",
                "ORBIT_HUB_ENV_FILE": "/opt/sample-config/hub.env",
            },
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(
            "ExecStart=/opt/sample-hub/current/.venv/bin/orbit-hub --config /opt/sample-config/hub.toml serve",
            result.stdout,
        )
        self.assertIn("WorkingDirectory=/opt/sample-hub/current\n", result.stdout)
        self.assertIn("EnvironmentFile=/opt/sample-config/hub.env\n", result.stdout)
        self.assertNotIn("@ORBIT_", result.stdout)

    def test_the_nightly_copy_needs_its_destination_and_copies_with_the_active_release(self):
        script = ROOT / "scripts/hub/render-unit.sh"
        paths = {
            "PATH": "/usr/bin:/bin",
            "ORBIT_HUB_BASE": "/opt/sample-hub",
            "ORBIT_HUB_CONFIG": "/opt/sample-config/hub.toml",
            "ORBIT_HUB_ENV_FILE": "/opt/sample-config/hub.env",
        }

        def render(name, **variables):
            return subprocess.run(
                ["bash", str(script), name],
                env={**paths, **variables},
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )

        missing = render("orbit-hub-backup.service")
        self.assertNotEqual(missing.returncode, 0)
        self.assertIn("ORBIT_HUB_BACKUP_DIR is missing", missing.stderr)
        service = render("orbit-hub-backup.service", ORBIT_HUB_BACKUP_DIR="/mnt/sample-copies")
        self.assertEqual(service.returncode, 0, service.stderr)
        self.assertIn(
            "ExecStart=/opt/sample-hub/current/.venv/bin/orbit-hub --config"
            " /opt/sample-config/hub.toml backup /mnt/sample-copies\n",
            service.stdout,
        )
        self.assertIn("Type=oneshot\n", service.stdout)
        self.assertNotIn("@ORBIT_", service.stdout)
        timer = render("orbit-hub-backup.timer")
        self.assertEqual(timer.returncode, 0, timer.stderr)
        self.assertIn("OnCalendar=*-*-* 03:30:00\n", timer.stdout)
        self.assertIn("Persistent=true\n", timer.stdout)
        unknown = render("../../../etc/passwd")
        self.assertEqual(unknown.returncode, 2)

    def test_real_harness_passes_the_selected_profile_and_token_to_its_process(self):
        module = self.harness()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            paths = module.Paths(root)
            paths.secrets.mkdir()
            paths.hermes_token.write_text("fixture-token")
            hermes = root / "hermes"
            hermes.write_text(
                '#!/bin/sh\nprintf "%s\\n" "$@"\n'
                'test "${ORBIT_FAKE_TOKEN:-}" = fixture-token || exit 73\n'
            )
            hermes.chmod(0o700)
            log = root / "launch.log"
            with patch.dict(
                os.environ,
                {
                    "PATH": "/usr/bin:/bin",
                    "HOME": str(root),
                    "ORBIT_HUB_HERMES": str(hermes),
                    "ORBIT_TEST_HERMES_PROFILE": "fixture-assistant",
                    "ORBIT_TEST_HERMES_TOKEN_ENV": "ORBIT_FAKE_TOKEN",
                },
                clear=True,
            ):
                process = module.start_hermes(paths, 8653, log)
                try:
                    self.assertEqual(process.popen.wait(timeout=10), 0)
                finally:
                    process.stop(10)
            self.assertEqual(
                log.read_text().splitlines(),
                [
                    "--profile",
                    "fixture-assistant",
                    "serve",
                    "--isolated",
                    "--host",
                    "127.0.0.1",
                    "--port",
                    "8653",
                ],
            )
