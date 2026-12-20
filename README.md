# toolkit

Toolkit is a cross-platform Python toolset for common developer utilities.

## envrun CLI

Install the current checkout as a user-level command from the repository root:

```powershell
uv tool install --editable .
```

This installs an editable tool from the local checkout; after installation,
`envrun` can be called directly from a project directory. Dependencies and the
CLI entry point are declared in this project's `pyproject.toml`.

After creating a GitHub release, users can install its tag directly:

```powershell
uv tool install git+https://github.com/xupeixuan/toolkit.git@v0.1.0
```

```powershell
envrun set API_TOKEN
envrun get API_TOKEN
envrun import
envrun export-env
envrun -- terraform plan
```

`envrun` stores values under `env-secrets:<project>` and uses the current
directory name unless `-p` is supplied. Its effective value priority is:
existing process environment, system keyring, then a non-empty `.env` value.
The `.env` file is a key manifest and fallback; `export-env` emits only those
keys as `KEY=VALUE` lines and does not print diagnostics. Keep only variable
names in `.env` after importing secrets, for example `API_TOKEN=`; this lets
`envrun` discover keyring entries without leaving their values in the file.

## GitHub releases

Update `project.version` in `pyproject.toml`, then push a matching `v`-prefixed
tag. The release workflow builds the wheel and source archive and attaches them
to a GitHub Release.

```powershell
git tag -a v0.2.0 -m "Release v0.2.0"
git push origin v0.2.0
```