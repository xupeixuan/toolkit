import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import call, patch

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
                "env-run:demo",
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

    def test_list_prints_current_project_key_names_from_index_and_dotenv(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            env_path = Path(directory) / ".env"
            env_path.write_text(
                "MANIFEST_KEY=manifest-secret\nSHARED_KEY=dotenv-secret\n",
                encoding="utf-8",
            )
            index_path = Path(directory) / "index.json"
            current_project = Path.cwd().name
            index_path.write_text(
                json.dumps(
                    {
                        "projects": {
                            current_project: ["KEYRING_KEY", "SHARED_KEY"],
                            "other": ["OTHER_KEY"],
                        }
                    }
                ),
                encoding="utf-8",
            )
            stdout = io.StringIO()
            with (
                patch.object(envrun, "_index_path", return_value=index_path),
                contextlib.redirect_stdout(stdout),
            ):
                status = envrun.main(["--list", "-e", str(env_path)])

        self.assertEqual(0, status)
        self.assertEqual(
            "KEYRING_KEY\nMANIFEST_KEY\nSHARED_KEY\n",
            stdout.getvalue(),
        )
        self.assertNotIn("manifest-secret", stdout.getvalue())
        self.assertNotIn("dotenv-secret", stdout.getvalue())

    def test_status_prints_indexed_projects_and_current_dotenv_keys(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            env_path = Path(directory) / ".env"
            env_path.write_text("LOCAL_KEY=local-secret\n", encoding="utf-8")
            index_path = Path(directory) / "index.json"
            current_project = Path.cwd().name
            index_path.write_text(
                json.dumps(
                    {
                        "projects": {
                            current_project: ["INDEXED_KEY"],
                            "other": ["OTHER_KEY"],
                        }
                    }
                ),
                encoding="utf-8",
            )
            stdout = io.StringIO()
            with (
                patch.object(envrun, "_index_path", return_value=index_path),
                contextlib.redirect_stdout(stdout),
            ):
                status = envrun.main(["--status", "-e", str(env_path)])

        self.assertEqual(0, status)
        expected = "".join(
            f"{project}:\n" + "".join(f"  {key}\n" for key in sorted(keys))
            for project, keys in sorted(
                {
                    current_project: {"INDEXED_KEY", "LOCAL_KEY"},
                    "other": {"OTHER_KEY"},
                }.items()
            )
        )
        self.assertEqual(
            expected,
            stdout.getvalue(),
        )
        self.assertNotIn("local-secret", stdout.getvalue())

    def test_list_and_status_can_filter_by_project(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            env_path = Path(directory) / ".env"
            env_path.write_text("MANIFEST_KEY=local-secret\n", encoding="utf-8")
            index_path = Path(directory) / "index.json"
            index_path.write_text(
                json.dumps({"projects": {"demo": ["DEMO_KEY"], "other": ["OTHER_KEY"]}}),
                encoding="utf-8",
            )
            with patch.object(envrun, "_index_path", return_value=index_path):
                list_output = io.StringIO()
                with contextlib.redirect_stdout(list_output):
                    list_status = envrun.main(
                        ["-l", "-p", "other", "-e", str(env_path)]
                    )

                status_output = io.StringIO()
                with contextlib.redirect_stdout(status_output):
                    status_status = envrun.main(
                        ["-s", "-p", "demo", "-e", str(env_path)]
                    )

        self.assertEqual(0, list_status)
        self.assertEqual("OTHER_KEY\n", list_output.getvalue())
        self.assertEqual(0, status_status)
        self.assertEqual("demo:\n  DEMO_KEY\n", status_output.getvalue())

    def test_get_prints_only_the_requested_credential(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            index_path = Path(directory) / "index.json"
            stdout = io.StringIO()
            stderr = io.StringIO()
            with (
                patch.object(envrun, "_index_path", return_value=index_path),
                patch.object(envrun, "_read_credential", return_value="secret-value"),
                contextlib.redirect_stdout(stdout),
                contextlib.redirect_stderr(stderr),
            ):
                status = envrun.main(["-p", "demo", "get", "API_TOKEN"])

            self.assertEqual(0, status)
            self.assertEqual("secret-value\n", stdout.getvalue())
            self.assertEqual("", stderr.getvalue())
            self.assertEqual(
                {"projects": {"demo": ["API_TOKEN"]}},
                json.loads(index_path.read_text(encoding="utf-8")),
            )

    def test_read_migrates_a_legacy_service_credential(self) -> None:
        with (
            patch.object(
                envrun.keyring,
                "get_password",
                side_effect=[None, "legacy-secret"],
            ) as get_password,
            patch.object(envrun.keyring, "set_password") as set_password,
            patch.object(envrun.keyring, "delete_password") as delete_password,
        ):
            value = envrun._read_credential("env-run:demo", "TOKEN")

        self.assertEqual("legacy-secret", value)
        self.assertEqual(
            [
                call("env-run:demo", "TOKEN"),
                call("env-secrets:demo", "TOKEN"),
            ],
            get_password.call_args_list,
        )
        set_password.assert_called_once_with(
            "env-run:demo",
            "TOKEN",
            "legacy-secret",
        )
        delete_password.assert_called_once_with("env-secrets:demo", "TOKEN")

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

    def test_exec_loads_indexed_project_credentials(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            env_path = Path(directory) / ".env"
            index_path = Path(directory) / "index.json"
            index_path.write_text(
                json.dumps({"projects": {"demo": ["API_TOKEN"]}}),
                encoding="utf-8",
            )
            with (
                patch.object(envrun, "_index_path", return_value=index_path),
                patch.dict(os.environ, {}, clear=True),
                patch.object(
                    envrun,
                    "_read_credential",
                    return_value="credential-value",
                ) as read_credential,
                patch.object(
                    envrun.subprocess,
                    "run",
                    return_value=type("Completed", (), {"returncode": 0})(),
                ) as run,
                contextlib.redirect_stderr(io.StringIO()),
            ):
                status = envrun.main(
                    [
                        "-p",
                        "demo",
                        "-e",
                        str(env_path),
                        "--",
                        "terraform",
                        "plan",
                    ]
                )

        self.assertEqual(0, status)
        read_credential.assert_called_once_with("env-run:demo", "API_TOKEN")
        self.assertEqual(
            "credential-value",
            run.call_args.kwargs["env"]["API_TOKEN"],
        )

    def test_import_uses_project_service_and_skips_empty_values(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            env_path = Path(directory) / "secrets.env"
            index_path = Path(directory) / "index.json"
            env_path.write_text("TOKEN=secret\nEMPTY=\nUNSET\n", encoding="utf-8")
            with (
                patch.object(envrun, "_index_path", return_value=index_path),
                patch.object(envrun.keyring, "set_password") as set_password,
                patch.object(envrun.keyring, "delete_password") as delete_password,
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
            set_password.assert_called_once_with("env-run:demo", "TOKEN", "secret")
            delete_password.assert_called_once_with("env-secrets:demo", "TOKEN")
            self.assertEqual(
                {"projects": {"demo": ["TOKEN"]}},
                json.loads(index_path.read_text(encoding="utf-8")),
            )

    def test_set_and_delete_update_the_local_index(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            index_path = Path(directory) / "index.json"
            with (
                patch.object(envrun, "_index_path", return_value=index_path),
                patch.object(envrun.keyring, "set_password"),
                patch.object(envrun.keyring, "delete_password"),
                contextlib.redirect_stderr(io.StringIO()),
            ):
                status = envrun.main(["-p", "demo", "set", "TOKEN", "secret"])

            self.assertEqual(0, status)
            with patch.object(envrun, "_index_path", return_value=index_path):
                self.assertEqual({"demo": {"TOKEN"}}, envrun._load_index())
                with (
                    patch.object(envrun.keyring, "delete_password"),
                    contextlib.redirect_stderr(io.StringIO()),
                ):
                    status = envrun.main(["-p", "demo", "del", "TOKEN"])
                self.assertEqual(0, status)
                self.assertEqual({}, envrun._load_index())


if __name__ == "__main__":
    unittest.main()
