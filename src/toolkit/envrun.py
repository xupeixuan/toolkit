"""Project-scoped environment and credential CLI."""

from __future__ import annotations

import argparse
import getpass
import os
import re
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

import keyring
from dotenv import dotenv_values

SERVICE_PREFIX = "env-secrets:"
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
    return f"{SERVICE_PREFIX}{project}"


def _validate_key(key: str) -> str:
    if not KEY_PATTERN.fullmatch(key):
        raise EnvRunError(
            f"Invalid environment variable name {key!r}; "
            "expected [A-Za-z_][A-Za-z0-9_]*"
        )
    return key


def _read_credential(service: str, key: str) -> str | None:
    try:
        return keyring.get_password(service, key)
    except keyring.errors.KeyringError as exc:
        raise EnvRunError(f"Could not read the system credential store: {exc}") from exc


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
        default=Path.cwd().name,
        help="credential project name (default: current directory name)",
    )
    parser.add_argument(
        "-e",
        "--env-file",
        type=Path,
        default=Path(".env"),
        help="dotenv file (default: .env in the current directory)",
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
    service: str,
    env_path: Path,
) -> int:
    if not command:
        raise EnvRunError("A command must follow '--'")
    env_values = _parse_env_file(env_path)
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
    service = _service_name(args.project)
    env_path = args.env_file.expanduser()

    try:
        if child_command or command_index >= 0:
            return _run_command(child_command, service, env_path)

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
            print(f"[keyring] stored {key}", file=sys.stderr)
            return 0

        if args.subcommand == "get":
            key = _validate_key(args.key)
            value = _read_credential(service, key)
            if value is None:
                raise EnvRunError(f"Credential not found: {key}")
            print(value)
            return 0

        if args.subcommand == "del":
            key = _validate_key(args.key)
            try:
                keyring.delete_password(service, key)
            except keyring.errors.PasswordDeleteError as exc:
                raise EnvRunError(f"Credential not found: {key}") from exc
            except keyring.errors.KeyringError as exc:
                raise EnvRunError(
                    f"Could not delete the credential from the system credential store: {exc}"
                ) from exc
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
