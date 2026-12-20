import contextlib
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from toolkit import envrun


class EnvRunTests(unittest.TestCase):
    def test_keyring_overrides_dotenv_and_existing_environment_is_preserved(
        self,
    ) -> None:
        values = {
            "FROM_KEYRING": "dotenv",
            "FROM_ENVIRONMENT": "dotenv",
            "FROM_DOTENV": "dotenv-only",
        }
        with (
            patch.dict(os.environ, {"FROM_ENVIRONMENT": "existing"}, clear=False),
            patch.object(
                envrun,
                "_read_credential",
                side_effect=lambda _service, key: (
                    "keyring-secret" if key == "FROM_KEYRING" else None
                ),
            ),
        ):
            resolved = envrun._resolve_environment(
                "env-secrets:demo",
                values,
                quiet=True,
            )

        self.assertEqual(
            {
                "FROM_KEYRING": "keyring-secret",
                "FROM_ENVIRONMENT": "existing",
                "FROM_DOTENV": "dotenv-only",
            },
            resolved,
        )

    def test_export_env_prints_only_assignments(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            env_path = Path(directory) / ".env"
            env_path.write_text("TOKEN=from-dotenv\nEMPTY=\n", encoding="utf-8")
            stdout = io.StringIO()
            stderr = io.StringIO()
            with (
                patch.object(envrun, "_read_credential", return_value=None),
                contextlib.redirect_stdout(stdout),
                contextlib.redirect_stderr(stderr),
            ):
                status = envrun.main(["-e", str(env_path), "export-env"])

        self.assertEqual(0, status)
        self.assertEqual("TOKEN=from-dotenv\n", stdout.getvalue())
        self.assertEqual("", stderr.getvalue())

    def test_get_prints_only_the_requested_credential(self) -> None:
        stdout = io.StringIO()
        stderr = io.StringIO()
        with (
            patch.object(envrun, "_read_credential", return_value="secret-value"),
            contextlib.redirect_stdout(stdout),
            contextlib.redirect_stderr(stderr),
        ):
            status = envrun.main(["get", "API_TOKEN"])

        self.assertEqual(0, status)
        self.assertEqual("secret-value\n", stdout.getvalue())
        self.assertEqual("", stderr.getvalue())

    def test_exec_passes_resolved_values_and_returns_child_exit_code(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            env_path = Path(directory) / ".env"
            env_path.write_text("TOKEN=from-dotenv\n", encoding="utf-8")
            with (
                patch.object(envrun, "_read_credential", return_value="secret"),
                patch.object(
                    envrun.subprocess,
                    "run",
                    return_value=type("Completed", (), {"returncode": 7})(),
                ) as run,
                contextlib.redirect_stderr(io.StringIO()),
            ):
                status = envrun.main(["-e", str(env_path), "--", "terraform", "plan"])

        self.assertEqual(7, status)
        self.assertEqual(
            "secret",
            run.call_args.kwargs["env"]["TOKEN"],
        )

    def test_import_uses_project_service_and_skips_empty_values(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            env_path = Path(directory) / "secrets.env"
            env_path.write_text("TOKEN=secret\nEMPTY=\nUNSET\n", encoding="utf-8")
            with (
                patch.object(envrun.keyring, "set_password") as set_password,
                contextlib.redirect_stderr(io.StringIO()),
            ):
                status = envrun.main(
                    [
                        "import",
                        str(env_path),
                        "--project",
                        "demo",
                    ]
                )

        self.assertEqual(0, status)
        set_password.assert_called_once_with("env-secrets:demo", "TOKEN", "secret")


if __name__ == "__main__":
    unittest.main()
