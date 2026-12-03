# Changelog

## Unreleased

### Added

- Preflight requires a `mail` attribute for internal users (`katello_internal_users`), matching what the Foreman API demands.
- Role tags and a fact-gathering guard let tagged and fact-free runs behave; the README tag list matches.
- `tuning.yml` falls back to safe defaults when computed thread/pool values exceed their upper bounds, instead of writing out-of-range settings.

### Fixed

- `--check` no longer crashes on the read-only `command` and `uri` tasks used for state checks; they now run outside check mode or are skipped appropriately.
- Credentials no longer appear in `set_fact`, `assert` and `content.yml` task output (`no_log` where tokens and passwords pass through).
- `katello_ldap_auth_sources` entries with `state: absent` pass assertions and lookup, so removing an auth source works.
- `foremanctl` features and aliases are purged to the managed set, including stale entries added outside the role, and a `null` `foreman_puma_workers` is no longer misread as enabled.
- `tuned` profile edits reload the active `katello` profile instead of leaving the old settings live, and the `tuned-adm active` probe tolerates failure.
- Proxy checks read `katello_ssl_mode` from the server host's own variables, so setting it at play level works; the proxy bundle script runs under bash so `set -o pipefail` is valid.
- Post-install `foreman-installer` reruns no longer always pass `--certs-update-server --certs-update-server-ca`, which could renew certificates unnecessarily.
- Requirements drift: stale `molecule-plugins[podman]` removed from `requirements-dev.txt`, and the `ansible-core` floor in `molecule/requirements.txt` matches `meta/main.yml`.
- README Testing section realigned with what `verify.yml` actually asserts and the scenario's real runtime.
