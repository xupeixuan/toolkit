"""Project-scoped environment and credential CLI."""

from __future__ import annotations

import argparse
import getpass
import json
import os
import re
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

import keyring
from dotenv import dotenv_values

SERVICE_PREFIX = "env-run"
LEGACY_SERVICE_PREFIX = "env-secrets"
KEY_PATTERN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class EnvRunError(RuntimeError):
    pass


def _parse_env_file(path: Path, *, required: bool = False) -> dict[str, str | None]:
    if not path.is_file():
        if required:
            raise EnvRunError(f"Environment file not found: {path}")
        return {}

    return {
        key: value
        for key, value in dotenv_values(path, encoding="utf-8").items()
        if KEY_PATTERN.fullmatch(key)
    }


def _service_name(project: str) -> str:
    project = project.strip()
    if not project:
        raise EnvRunError("Project name must not be empty")
    return f"{SERVICE_PREFIX}:{project}"


def _legacy_service_name(service: str) -> str | None:
    service_prefix = f"{SERVICE_PREFIX}:"
    if not service.startswith(service_prefix):
        return None
    return f"{LEGACY_SERVICE_PREFIX}:{service[len(service_prefix):]}"


def _index_path() -> Path:
    return Path.home() / ".envrun" / "index.json"


def _load_index() -> dict[str, set[str]]:
    path = _index_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise EnvRunError(f"Could not read the local key index at {path}: {exc}") from exc

    if not isinstance(data, dict) or not isinstance(data.get("projects"), dict):
        raise EnvRunError(f"Invalid local key index: {path}")

    projects: dict[str, set[str]] = {}
    for project, keys in data["projects"].items():
        if (
            not isinstance(project, str)
            or not project.strip()
            or not isinstance(keys, list)
            or any(
                not isinstance(key, str) or not KEY_PATTERN.fullmatch(key)
                for key in keys
            )
        ):
            raise EnvRunError(f"Invalid local key index: {path}")
        projects[project] = set(keys)
    return projects


def _write_index(projects: dict[str, set[str]]) -> None:
    path = _index_path()
    data = {
        "projects": {
            project: sorted(keys)
            for project, keys in sorted(projects.items())
            if keys
        }
    }
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(data, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
    except OSError as exc:
        raise EnvRunError(f"Could not write the local key index at {path}: {exc}") from exc


def _record_keys(project: str, keys: set[str]) -> None:
    projects = _load_index()
    projects.setdefault(project, set()).update(keys)
    _write_index(projects)


def _forget_key(project: str, key: str) -> None:
    projects = _load_index()
    if project in projects:
        projects[project].discard(key)
        if not projects[project]:
            del projects[project]
    _write_index(projects)


def _list_project_keys(
    project: str,
    env_path: Path,
    *,
    include_manifest: bool,
) -> list[str]:
    indexed_keys = _load_index().get(project, set())
    manifest_keys = set(_parse_env_file(env_path)) if include_manifest else set()
    return sorted(indexed_keys | manifest_keys)


def _validate_key(key: str) -> str:
    if not KEY_PATTERN.fullmatch(key):
        raise EnvRunError(
            f"Invalid environment variable name {key!r}; "
            "expected [A-Za-z_][A-Za-z0-9_]*"
        )
    return key


def _read_credential(service: str, key: str) -> str | None:
    try:
        credential = keyring.get_password(service, key)
        if credential is not None:
            return credential

        legacy_service = _legacy_service_name(service)
        if legacy_service is None:
            return None
        credential = keyring.get_password(legacy_service, key)
        if credential is None:
            return None
        try:
            keyring.set_password(service, key, credential)
        except keyring.errors.KeyringError as exc:
            raise EnvRunError(
                f"Could not migrate credential {key!r} to the new service name: {exc}"
            ) from exc
        _remove_legacy_credential(service, key)
        return credential
    except keyring.errors.KeyringError as exc:
        raise EnvRunError(f"Could not read the system credential store: {exc}") from exc


def _remove_legacy_credential(service: str, key: str) -> None:
    legacy_service = _legacy_service_name(service)
    if legacy_service is None:
        return
    try:
        keyring.delete_password(legacy_service, key)
    except keyring.errors.PasswordDeleteError:
        pass
    except keyring.errors.KeyringError as exc:
        raise EnvRunError(
            f"Could not remove legacy credential {key!r} from the system credential store: {exc}"
        ) from exc


def _delete_credential(service: str, key: str) -> None:
    services = [service]
    legacy_service = _legacy_service_name(service)
    if legacy_service is not None:
        services.append(legacy_service)

    deleted = False
    for service_name in services:
        try:
            keyring.delete_password(service_name, key)
            deleted = True
        except keyring.errors.PasswordDeleteError:
            continue
        except keyring.errors.KeyringError as exc:
            raise EnvRunError(
                "Could not delete the credential from the system credential store: "
                f"{exc}"
            ) from exc
    if not deleted:
        raise EnvRunError(f"Credential not found: {key}")


def _resolve_environment(
    service: str,
    env_values: dict[str, str | None],
    *,
    quiet: bool = False,
) -> dict[str, str]:
    resolved: dict[str, str] = {}
    for key, env_value in env_values.items():
        if key in os.environ:
            resolved[key] = os.environ[key]
            continue

        credential = _read_credential(service, key)
        if credential is not None:
            resolved[key] = credential
            if not quiet:
                print(f"[keyring] loaded {key}", file=sys.stderr)
        elif env_value:
            resolved[key] = env_value
            if not quiet:
                print(
                    f"[.env] using fallback for {key}; consider importing it "
                    "into the system credential manager",
                    file=sys.stderr,
                )
    return resolved


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Load project credentials from the system keyring and .env",
    )
    parser.add_argument(
        "-p",
        "--project",
        default=None,
        help="credential project name (default: current directory name)",
    )
    parser.add_argument(
        "-e",
        "--env-file",
        type=Path,
        default=Path(".env"),
        help="dotenv file (default: .env in the current directory)",
    )
    listing = parser.add_mutually_exclusive_group()
    listing.add_argument(
        "-l",
        "--list",
        "--list-keys",
        dest="list_keys",
        action="store_true",
        help="list key names for the current project",
    )
    listing.add_argument(
        "-s",
        "--status",
        action="store_true",
        help="list indexed projects and their key names",
    )
    subparsers = parser.add_subparsers(dest="subcommand")

    set_parser = subparsers.add_parser("set", help="store one credential")
    set_parser.add_argument("key")
    set_parser.add_argument("value", nargs="?")

    get_parser = subparsers.add_parser("get", help="print one stored credential")
    get_parser.add_argument("key")

    delete_parser = subparsers.add_parser("del", help="delete one credential")
    delete_parser.add_argument("key")

    import_parser = subparsers.add_parser(
        "import",
        help="import non-empty values from a dotenv file",
    )
    import_parser.add_argument("path", nargs="?", type=Path)

    subparsers.add_parser(
        "export-env",
        help="print resolved variables as KEY=VALUE lines",
    )
    for subparser in subparsers.choices.values():
        subparser.add_argument(
            "-p",
            "--project",
            default=argparse.SUPPRESS,
            help=argparse.SUPPRESS,
        )
        subparser.add_argument(
            "-e",
            "--env-file",
            type=Path,
            default=argparse.SUPPRESS,
            help=argparse.SUPPRESS,
        )
    return parser


def _run_command(
    command: list[str],
    project: str,
    service: str,
    env_path: Path,
) -> int:
    if not command:
        raise EnvRunError("A command must follow '--'")
    env_values = _parse_env_file(env_path)
    indexed_keys = _load_index().get(project, set())
    env_values = {key: None for key in indexed_keys} | env_values
    resolved = _resolve_environment(service, env_values)
    child_env = os.environ.copy()
    child_env.update(resolved)
    try:
        return subprocess.run(command, env=child_env, check=False).returncode
    except FileNotFoundError as exc:
        raise EnvRunError(f"Command not found: {command[0]}") from exc


def main(argv: Sequence[str] | None = None) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    command_index = arguments.index("--") if "--" in arguments else -1
    if command_index >= 0:
        cli_arguments = arguments[:command_index]
        child_command = arguments[command_index + 1 :]
    else:
        cli_arguments = arguments
        child_command = []

    parser = _build_parser()
    args = parser.parse_args(cli_arguments)
    project = (args.project or Path.cwd().name).strip()
    service = _service_name(project)
    env_path = args.env_file.expanduser()

    try:
        if child_command or command_index >= 0:
            return _run_command(child_command, project, service, env_path)

        if args.list_keys:
            keys = _list_project_keys(
                project,
                env_path,
                include_manifest=args.project is None,
            )
            if keys:
                print("\n".join(keys))
            else:
                print(f"No keys found for project '{project}'.")
            return 0

        if args.status:
            projects = _load_index()
            if args.project is not None:
                keys = projects.get(project, set())
                if keys:
                    print(f"{project}:")
                    for key in sorted(keys):
                        print(f"  {key}")
                else:
                    print(f"No keys found for project '{project}'.")
                return 0

            manifest_keys = set(_parse_env_file(env_path))
            if manifest_keys:
                projects.setdefault(project, set()).update(manifest_keys)
            if not projects:
                print("No projects found.")
                return 0
            for project_name, keys in sorted(projects.items()):
                print(f"{project_name}:")
                for key in sorted(keys):
                    print(f"  {key}")
            return 0

        if args.subcommand == "set":
            key = _validate_key(args.key)
            value = (
                args.value
                if args.value is not None
                else getpass.getpass(f"Value for {key}: ")
            )
            try:
                keyring.set_password(service, key, value)
            except keyring.errors.KeyringError as exc:
                raise EnvRunError(
                    f"Could not store the credential in the system credential store: {exc}"
                ) from exc
            _remove_legacy_credential(service, key)
            _record_keys(project, {key})
            print(f"[keyring] stored {key}", file=sys.stderr)
            return 0

        if args.subcommand == "get":
            key = _validate_key(args.key)
            value = _read_credential(service, key)
            if value is None:
                raise EnvRunError(f"Credential not found: {key}")
            _record_keys(project, {key})
            print(value)
            return 0

        if args.subcommand == "del":
            key = _validate_key(args.key)
            _delete_credential(service, key)
            _forget_key(project, key)
            print(f"[keyring] deleted {key}", file=sys.stderr)
            return 0

        if args.subcommand == "import":
            import_path = args.path if args.path is not None else env_path
            import_path = import_path.expanduser()
            values = _parse_env_file(import_path, required=True)
            imported = 0
            try:
                for key, value in values.items():
                    if value is None or value == "":
                        continue
                    keyring.set_password(service, key, value)
                    _remove_legacy_credential(service, key)
                    _record_keys(project, {key})
                    imported += 1
            except keyring.errors.KeyringError as exc:
                raise EnvRunError(
                    f"Could not import credentials into the system credential store: {exc}"
                ) from exc
            print(
                f"[keyring] imported {imported} credential(s) from {import_path}",
                file=sys.stderr,
            )
            return 0

        if args.subcommand == "export-env":
            values = _parse_env_file(env_path, required=True)
            resolved = _resolve_environment(service, values, quiet=True)
            if any("\n" in value or "\r" in value for value in resolved.values()):
                raise EnvRunError(
                    "Cannot export a multiline value as a single KEY=VALUE line"
                )
            for key, value in resolved.items():
                print(f"{key}={value}")
            return 0

        parser.print_help()
        return 2
    except EnvRunError as exc:
        print(f"envrun: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
