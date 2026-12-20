# toolkit

A cross-platform Python CLI for managing project-scoped credentials and using
them in local commands.

## Highlights

- Store credentials in the operating system's credential manager.
- Load project credentials into child processes without putting secret values
  in command-line arguments.
- Import credentials from `.env`, or keep variable names there as a manifest.
- List known projects and key names without displaying credential values.

## Installation

Requires Python 3.15 or later and [uv](https://docs.astral.sh/uv/).

Install the latest GitHub release as a standalone command:

```powershell
uv tool install git+https://github.com/xupeixuan/toolkit.git@v0.1.0
```

### Troubleshooting

If uv reports `mismatched algorithms: client sha1; server sha256`, the installed
uv version cannot fetch this repository's SHA-256 Git object format. As a
workaround, use Git to check out the release tag and install that local copy:

```powershell
git clone --depth 1 --branch v0.1.0 https://github.com/xupeixuan/toolkit.git toolkit-v0.1.0
uv tool install .\toolkit-v0.1.0
```

## Quick start

Add the variable names your command needs to `.env`. Values can be blank when
the credentials are stored in the system credential manager:

```dotenv
API_TOKEN=
```

Store a credential; `envrun` prompts for the value:

```powershell
envrun set API_TOKEN
```

Run a command with the project's resolved environment:

```powershell
envrun -- terraform plan
```

## Commands

| Command | Description |
| --- | --- |
| `envrun set KEY [VALUE]` | Store a credential. Prompts when `VALUE` is omitted. |
| `envrun get KEY` | Print one credential. |
| `envrun del KEY` | Delete one credential. |
| `envrun import [PATH]` | Import non-empty values from a dotenv file. Defaults to the selected env file. |
| `envrun export-env` | Print resolved variables as `KEY=VALUE` lines. |
| `envrun -- COMMAND [ARGS...]` | Run a command with resolved variables in its environment. |
| `envrun -l` / `envrun --list` | List key names for the current project. `--list-keys` is also accepted. |
| `envrun -s` / `envrun --status` | List indexed projects and their key names. |

Use `-p, --project PROJECT` to choose a project. With `-l` or `-s`, it limits
the listing to that project. Use `-e, --env-file PATH` to select a dotenv file.
Run `envrun --help` (or `envrun -h`) for general help, or
`envrun COMMAND --help` for help with a specific command.

## Troubleshooting

To check whether a project's credential is available to a child process, print
the selected variable from that process:

```powershell
envrun -p demo -- powershell -NoProfile -Command "Get-ChildItem Env:API_TOKEN"
```

This prints the credential value. Avoid sharing the output or saving it in
logs.

## Projects and credential resolution

By default, the current directory name identifies the project. Credentials are
stored under `env-run:<project>`, keeping projects separate.

When running a child command with `--`, `envrun` loads the selected project's
indexed keyring entries as well as variables listed in the dotenv file. For
each variable, it uses the first available value in this order:

1. The existing process environment.
2. The system credential manager.
3. A non-empty value from the dotenv file.

The dotenv file can therefore contain only variable names, such as `API_TOKEN=`,
after importing or setting credentials. `export-env` prints resolved values;
avoid sending its output to logs or other public locations.

`-l` reads key names from the local index and the current dotenv file.
`-s` reads indexed project names and keys, and includes keys from the current
dotenv file. The index is stored at `~/.envrun/index.json` (on Windows,
`%USERPROFILE%\.envrun\index.json`) and contains names only, never credential
values. The generic keyring interface does not enumerate stored credentials,
so entries created outside `envrun` are recorded when accessed through
`envrun`, rather than discovered automatically. Credentials stored under the
previous `env-secrets:` service name are migrated when accessed.

## Development

From the repository root, install the current checkout as an editable tool:

```powershell
uv tool install --editable .
```

Run the test suite with:

```powershell
uv run python -m unittest discover -s tests
```

## Releases

Update `project.version` in `pyproject.toml`, then push a matching `v`-prefixed
tag. The release workflow builds a wheel and source archive and attaches them
to a GitHub Release.

```powershell
git tag -a v0.2.0 -m "Release v0.2.0"
git push origin v0.2.0
```
