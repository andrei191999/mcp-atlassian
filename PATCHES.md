# Patches — upd/uni-335-336

Patches applied on top of `upd/v0.23.1` (commit `5be93a04`), branch `upd/uni-335-336`.

---

Patch numbers are stable identifiers referenced elsewhere and are not renumbered. Sections are listed in numeric order. Patch 18 is intentionally unassigned (the number was skipped; the D18 change is Patch 10).

---

## Patch 1 — UNI-335: Write-tool confirmation meta

**Linear:** UNI-335
**Commit:** `025cbbc`
**Files changed:**
- `src/mcp_atlassian/servers/jira.py` — add `WRITE_TOOL_META` constant + 25 decorator changes
- `tests/unit/servers/test_jira_write_meta.py` — 4 tests (tool enumeration + wire)

**Rationale:**
Claude Code's `anthropic/requiresUserInteraction` tool meta flag causes the client to always prompt the user before executing a write tool, even under `--dangerously-skip-permissions` (bypass mode). Without it, automation in bypass mode can silently create/update/delete Jira items. Adding `meta=WRITE_TOOL_META` to every write-tagged `@jira_mcp.tool()` decorator is the lowest-risk approach — no FastMCP private API, explicit per-tool, easy to audit. A test asserts the invariant "write tag ⟺ meta flag" for every registered tool and will catch any new write tool that ships without the flag.

**Re-applying on upstream upgrade:**
1. Rebase `upd/uni-335-336` onto the new `upd/v0.23.x` base.
2. If conflicts appear in `servers/jira.py`, grep for new `tags={"jira", "write", ...}` decorators that lack `meta=WRITE_TOOL_META` and add it.
3. Run `grep -c 'meta=WRITE_TOOL_META' src/mcp_atlassian/servers/jira.py` and update `EXPECTED_WRITE_COUNT` in the test if the count changed.
4. Run `uv run pytest tests/unit/servers/test_jira_write_meta.py`.

---

## Patch 2 — UNI-336: PAT from OS keyring + `--store-jira-pat` CLI

**Linear:** UNI-336
**Commit:** `6b5146c`
**Files changed:**
- `src/mcp_atlassian/jira/config.py` — add `JIRA_PAT_KEYRING_SERVICE` constant + keyring fallback in `from_env()`
- `src/mcp_atlassian/__init__.py` — add `_read_pat_secret()` helper + `--store-jira-pat` CLI flag
- `tests/unit/jira/test_keyring_pat.py` — 12 tests (config logic + CLI)

**Rationale:**
The plugin's `.mcp.json` sets `JIRA_PERSONAL_TOKEN=${UPD_JIRA_TEST_TOKEN:-}` which evaluates to an empty string in normal use, preventing any stale inherited token from the shell. `JiraConfig.from_env()` now falls back to `get_jira_pat_from_keyring(url)` (shared helper in `utils/environment.py`) when the env var is empty and basic auth is not configured. The shared helper is also used in `_check_service_auth()` so `get_available_services()` returns `jira: True` and the lifespan loads JiraConfig. `--store-jira-pat` is modelled on `--oauth-setup`: it reads the PAT via `getpass` on a TTY or one stdin line when piped, stores it in the OS keyring, and exits 0. The token is never echoed, logged, or committed. `keyring.errors.KeyringError` is the only caught exception (no bare `except`). The keyring username is `jira_keyring_username(url)` (strip + rstrip("/")) so trailing-slash variants are handled symmetrically. Basic auth is checked before the keyring lookup so Basic-auth setups never touch the keyring.

**Windows keyring backend confirmed:** `keyring.backends.Windows.WinVaultKeyring (priority: 5)`
**Round-trip verified:** store → read back → delete under `http://127.0.0.1:1` with `dummy-pat-123`.

**Re-applying on upstream upgrade:**
1. Check `from_env()` in `jira/config.py` — if upstream added their own keyring logic, reconcile.
2. Check `__init__.py` click options — if upstream added options, the `store_jira_pat` parameter position in `main()` must match its decorator order.
3. Run `uv run pytest tests/unit/jira/test_keyring_pat.py`.

---

## Patch 3 — D5: Disable FastMCP startup update check

**Linear:** D5 (UNI-335 plan item)
**Commit:** `473dfa1`
**Files changed:**
- `src/mcp_atlassian/__init__.py` — one `os.environ.setdefault(...)` line before fastmcp import
- `tests/unit/test_fastmcp_update_check.py` — 3 tests

**Rationale:**
FastMCP 3.4.x checks for updates and prints a banner on every startup (`check_for_updates='stable'` default). This causes a network call and console noise in the plugin context. `os.environ.setdefault("FASTMCP_CHECK_FOR_UPDATES", "off")` is placed before `from fastmcp import settings` so that the pydantic-settings singleton reads `"off"` at creation time. `setdefault` is a no-op if the user explicitly sets the var, so their preference is respected. The `.mcp.json` in the plugin sets it as belt-and-suspenders.

**FastMCP setting confirmed:** field `check_for_updates: Literal['stable','prerelease','off']`, env var `FASTMCP_CHECK_FOR_UPDATES`, env_prefix `FASTMCP_`.

**Re-applying on upstream upgrade:**
1. Verify the env var name still matches in the new FastMCP version: `python -c "import fastmcp.settings; print(fastmcp.settings.model_fields['check_for_updates'])"`.
2. Ensure the `setdefault` line is still before the first `from fastmcp import ...` in `__init__.py`.
3. Run `uv run pytest tests/unit/test_fastmcp_update_check.py`.

---

## Patch 4 — D12: MCP_ATLASSIAN_DISABLE_DOTENV

**Linear:** D12 (plan item)
**Files changed:**
- `src/mcp_atlassian/__init__.py` — `_DISABLE_DOTENV` flag; skips `dotenv_values()` at import time and `load_dotenv()` in `main()`
- `tests/unit/test_disable_dotenv.py` — 2 subprocess tests

**Rationale:**
`find_dotenv()` walks up from the installed package directory, which on Windows includes `%APPDATA%\uv\tools\...` and ultimately reaches `C:\Users\<user>`. A `~/.env` there could inject `READ_ONLY_MODE=false`, `JIRA_SSL_VERIFY=false`, or proxy settings. Setting `MCP_ATLASSIAN_DISABLE_DOTENV=true` in the plugin's `.mcp.json` prevents both the import-time `dotenv_values()` call (used for the truststore setting) and the `load_dotenv(override=True)` call in `main()`. An explicit `--env-file` argument is unaffected when the flag is not set. The `_DISABLE_DOTENV` variable is computed before the `from dotenv import` line and uses inline `os.getenv` (not a general assignment that would trigger E402) — imports after module-level setup code carry `# noqa: E402`.

**Keyring URL rules (also in this patch):**
- `--store-jira-pat`: `http://` is only allowed for loopback hosts (localhost, 127.0.0.1, ::1, used for the fake Jira); `https://` is required for all other hosts. Atlassian Cloud URLs are rejected (Cloud uses username+API token, not a PAT stored in the keyring).
- `get_jira_pat_from_keyring()`: same loopback rule applied at lookup time, so a misconfigured `JIRA_URL` with `http://` on a non-loopback host cannot leak the PAT over plain text.
- Basic auth (username+api_token) is checked before the keyring lookup in `_check_service_auth()`, so Basic-auth setups never touch the keyring.

**Re-applying on upstream upgrade:**
1. Check `__init__.py` for any new `load_dotenv()` or `dotenv_values()` calls introduced upstream and gate them on `_DISABLE_DOTENV`.
2. Verify the loopback set `{"localhost","127.0.0.1","::1"}` in `utils/environment.py` is still appropriate.
3. Run `uv run pytest tests/unit/test_disable_dotenv.py tests/unit/jira/test_keyring_pat.py tests/unit/servers/test_blocker_e2e.py`.

---

## Patch 5 — D13: stdio no-credentials exit

**Linear:** D13 (plan item)
**Files changed:**
- `src/mcp_atlassian/__init__.py` — `_check_jira_stdio_creds()` helper + call in `main()` after CLI env vars are applied, before the server is imported
- `tests/unit/test_no_creds_exit.py` — 7 tests

**Exit condition:** transport is `stdio` AND `JIRA_URL` is non-empty AND `get_available_services()` returns nothing truthy for *either* jira or confluence. A Confluence-only setup (Jira URL set but only Confluence credentials present) does NOT trigger the exit. HTTP/SSE transports and header-based multi-tenant setups are unaffected.

**Message variants:**

Atlassian Cloud URL (no PAT suggestion — `--store-jira-pat` rejects Cloud):
```
mcp-atlassian: no Jira credentials found for <url>. Set JIRA_USERNAME and JIRA_API_TOKEN (Atlassian Cloud).
```

Env auth vars partially set (names vars, never values):
```
mcp-atlassian: incomplete Jira credentials in environment (<VAR1>, <VAR2>).
```

Server/DC, keyring backend raises KeyringError:
```
mcp-atlassian: keyring unavailable (<ErrorType>). Store your token with: mcp-atlassian --store-jira-pat --jira-url <url>
```

Server/DC, no token (README-quoted exact text):
```
mcp-atlassian: no Jira credentials found for <normalized-url>. Store your token with: mcp-atlassian --store-jira-pat --jira-url <url>
```

**Re-applying on upstream upgrade:**
1. Check that the D13 block in `main()` is still placed after all CLI-arg env-var assignments and before `from mcp_atlassian.servers import main_mcp`.
2. Run `uv run pytest tests/unit/test_no_creds_exit.py`.

---

## Patch 6 — D14: READ_ONLY_MODE set-but-empty → read-only

**Linear:** D14 (plan item)
**Files changed:**
- `src/mcp_atlassian/utils/io.py` — rewrites `is_read_only_mode()` with a three-way env-var check; logs WARNING when the fail-safe fires
- `tests/unit/test_read_only_empty_env.py` — 6 tests (5 unit + 1 e2e through `Client(main_mcp)`)

**Rationale:**
When a plugin writes `READ_ONLY_MODE=${user_config.read_only:-}` and the user has not configured the option, the shell expands the variable to an empty string. `os.getenv("READ_ONLY_MODE", "false")` returns `""` (not `"false"`) when the var is SET to empty, so the old `is_env_extended_truthy` check returned False — all 13 tools appeared instead of the 8 read-only default. The fix distinguishes three states: UNSET (→ False, preserves upstream default), SET-but-empty/whitespace (→ True, fail-safe), and SET-with-value (→ parsed truthy/falsy). A WARNING is logged when the fail-safe fires: `"READ_ONLY_MODE is set but empty; defaulting to read-only"`. The `--read-only` CLI path is unaffected because Click always writes `"true"` or `"false"` (never empty) into `os.environ`.

**Re-applying on upstream upgrade:**
1. Check `utils/io.py` — if upstream rewrote `is_read_only_mode()` with its own logic, merge the three-way distinction in.
2. Run `uv run pytest tests/unit/test_read_only_empty_env.py`.

---

## Patch 7 — D14b / UNI-336 follow-up: whitespace JIRA_PERSONAL_TOKEN treated as unset

**Linear:** UNI-336 (follow-up)
**Files changed:**
- `src/mcp_atlassian/utils/environment.py` — strip whitespace from env var before truthy check in `_check_service_auth()`
- `src/mcp_atlassian/jira/config.py` — strip whitespace from `JIRA_PERSONAL_TOKEN` in `from_env()` before keyring-fallback branch
- `tests/unit/test_whitespace_pat.py` — 3 tests (keyring fallback, D13 subprocess exit, JiraConfig.from_env keyring)

**Rationale:**
The plugin may expand `JIRA_PERSONAL_TOKEN` to a whitespace-only string (e.g. `"   "`) rather than empty. Python's truthiness check treats any non-empty string as truthy, so the keyring fallback at `if not pat and service_name == "Jira"` was bypassed and the D13 early-exit guard never fired — the server appeared configured but failed on the first real API call. The fix strips whitespace before the truthy check in both `_check_service_auth()` (environment.py) and `from_env()` (jira/config.py) so that whitespace-only is equivalent to unset.

**Re-applying on upstream upgrade:**
1. Check `_check_service_auth()` in `utils/environment.py` — verify `os.getenv(pat_env)` is still stripped before the `if not pat` branch.
2. Check `from_env()` in `jira/config.py` — verify `os.getenv("JIRA_PERSONAL_TOKEN")` is still stripped before the `if not personal_token` keyring-fallback branch.
3. Run `uv run pytest tests/unit/test_whitespace_pat.py`.

---

## Patch 8 — UNI-361c: UPD CI

**Linear:** UNI-361c
**Branch:** `upd/ci`
**Files changed:**
- `.github/workflows/upd-ci.yml` — CI workflow for fork; replaces all upstream workflows
- `.github/dependabot.yml` — weekly github-actions updates targeting `upd/v0.23.1`
- `.github/upd-known-failures.txt` — allowed test failures on Linux CI
- `scripts/upd_check_junit.py` — validates pytest JUnit XML against known-failures list
- `scripts/upd_check_tag_version.py` — verifies wheel METADATA version matches git tag
- `.github/workflows/` — removes all 7 upstream workflows (claude.yml, docker-publish.yml, lint.yml, publish.yml, security.yml, stale.yml, tests.yml)

**Rationale:**
The upstream repo has 7 CI workflows that cannot be used in the fork context (wrong secrets, upstream-only triggers). This patch replaces them with a single `upd-ci.yml` that runs the pytest suite, gates on a known-failures allowlist, and verifies wheel version on tag pushes. The checker scripts are stdlib-only so they require no extra dependencies beyond what the project already has. The known-failures list is orchestrator-approved before commit, ensuring every listed failure has a documented reason.

**Re-applying on upstream upgrade:**
1. Rebase `upd/ci` onto the new `upd/v0.23.x` base.
2. If new upstream workflows are added, delete them and update the `upd-ci.yml` trigger branches if needed.
3. Re-run `uv run pre-commit run --files .github/workflows/upd-ci.yml scripts/upd_check_junit.py scripts/upd_check_tag_version.py`.
4. Update `.github/upd-known-failures.txt` if new platform-specific failures appear (requires orchestrator approval).

---

## Patch 9 — U-17: READ_ONLY_MODE unrecognised value → read-only (fail-closed)

**Linear:** UNI-361 follow-up (orchestrator decision U-17)
**Files changed:**
- `src/mcp_atlassian/utils/io.py` — `is_read_only_mode()` now recognises explicit falsy values (`false/0/no/n/off`) and explicit truthy values (`true/1/yes/y/on`), case-insensitive and trimmed; any other non-empty value returns True and logs a WARNING naming the value
- `tests/unit/test_read_only_empty_env.py` — tests for each class, including an unexpanded template (`${user_config.read_only}`) and a typo (`ture`)

**Rationale:**
Patch 6 made set-but-empty fail-safe, but any other unrecognised value (an unexpanded plugin template, a typo) was still parsed as "not truthy" → writes ENABLED. The plugin's safety therefore depended on Claude Code always expanding `READ_ONLY_MODE` correctly. Only an explicit falsy value now enables writes; everything else unrecognised fails closed: `"READ_ONLY_MODE has unrecognized value %r; defaulting to read-only"`. UNSET still returns False (upstream default) and empty/whitespace still returns True (Patch 6).

**Re-applying on upstream upgrade:**
1. Check `utils/io.py` — keep the explicit `_FALSY`/`_TRUTHY` sets and the fail-closed default on top of Patch 6.
2. Run `uv run pytest tests/unit/test_read_only_empty_env.py`.

---

## Patch 10 — D18: Transitions return the target status

**Linear:** D18 (2.3.0 plan item)
**Commit:** `b962ea2`
**Files changed:**
- `src/mcp_atlassian/jira/transitions.py` — handle `to` as a plain string (atlassian-python-api DC shape); cast `id` to `str`
- `tests/unit/jira/test_transitions.py` — new test `test_get_available_transitions_library_shape`

**Rationale:**
`atlassian.Jira.get_issue_transitions` returns `{"id": int, "name": str, "to": "<status name>"}` on DC 8.20 — `to` is a plain string, not a dict. The existing code only handled `to` as a dict (Cloud shape), so `to_status` was never set for DC transitions and agents lost the main disambiguator (transition names often differ from target status names). The fix adds `elif isinstance(transition["to"], str)` after the dict branch. `id` is also cast to `str` for consistency (the library returns an int). Existing tests are unaffected (they mock `to_status`/`status` keys directly).

**Re-applying on upstream upgrade:**
1. Check `get_available_transitions` in `jira/transitions.py` — ensure both the dict and string branches for `to` are present.
2. Ensure `id` is cast to `str`.
3. Run `uv run pytest tests/unit/jira/test_transitions.py`.

---

## Patch 11 — D19: get_field_options accepts an issue type ID

**Linear:** D19 (2.3.0 plan item)
**Commit:** `7a8cca1`
**Files changed:**
- `src/mcp_atlassian/jira/field_options.py` — match issue type by ID string in addition to name (L189)
- `src/mcp_atlassian/servers/jira.py` — update `field_id` and `issue_type` parameter descriptions
- `tests/unit/jira/test_field_options.py` — new test `test_options_server_dc_issue_type_by_id`

**Rationale:**
`jira_get_create_fields` and `jira_get_project_issue_types` return issue type IDs, but `get_field_options` only matched by name. Passing the numeric ID string (e.g. `"3"`) would silently return an empty list. The fix adds `or str(it.get("id", "")) == issue_type` to the name-comparison loop (2 LOC). Descriptions updated: `field_id` now notes that any DC create-screen field (e.g. `priority`) is accepted, not just custom fields; `issue_type` now says "name or ID". Behaviour for name matching is unchanged.

**Re-applying on upstream upgrade:**
1. Check `_get_field_options_server` in `jira/field_options.py` around the `issue_type_id` resolution loop — ensure the `or str(it.get("id", "")) == issue_type` clause is present.
2. Run `uv run pytest tests/unit/jira/test_field_options.py`.

---

## Patch 12 — D16: Surface read-tool errors instead of empty results

**Linear:** D16 (2.3.0 plan item)
**Commits:** `8060aea` (implementation), `3fc0995` (test gaps), `996887c` (pre-Task-10 per-handler AST guard), `304cb98` (lexical symlink walk, per-handler AST guard)
**Files changed:**
- `src/mcp_atlassian/utils/strict.py` (new) — `_STRICT_READS` ContextVar, `strict_reads()` context manager, `raise_if_strict(exc)` helper
- `src/mcp_atlassian/servers/error_handling.py` — wrap read-tagged tools in `strict_reads()` before `handle_tool_errors`
- `src/mcp_atlassian/utils/decorators.py` — improved HTTPError message (status + body snippet when message is empty)
- `src/mcp_atlassian/jira/projects.py` — `raise_if_strict(e)` before each swallowing `return` in 7 methods
- `src/mcp_atlassian/jira/boards.py` — `raise_if_strict(e)` in both except blocks of `get_all_agile_boards`; guard `e.response` before access
- `src/mcp_atlassian/jira/sprints.py` — `raise_if_strict(e)` in both except blocks of `get_all_sprints_from_board`; guard `e.response` before access
- `src/mcp_atlassian/jira/field_options.py` — `raise_if_strict(e)` in backend except; strict `ValueError` for "issue type not found" and "field not on screen"
- `src/mcp_atlassian/jira/fields.py` — `raise_if_strict(e)` in `get_fields` and `search_fields` except blocks
- `src/mcp_atlassian/servers/jira.py` — `get_issue` include blocks now record `include_errors[name]=str(e)` instead of silently returning the neutral default; D19 E501 fix
- `tests/unit/utils/test_strict.py` (new) — 3 tests for `strict_reads` / `raise_if_strict`
- `tests/unit/jira/test_strict_reads.py` (new) — 14 parametrized mixin-site tests + 2 field_options ValueError tests + AST guard
- `tests/unit/servers/test_strict_read_tools.py` (new) — 4 server-level tests
- `tests/unit/utils/test_decorators.py` (additive) — HTTPError empty-message test

**Rationale:**
Agents could not distinguish "nothing found" from "the call failed" — 14 mixin sites swallowed exceptions and returned `[]`/empty with `isError=false`. The fix is opt-in via a ContextVar (`_STRICT_READS`): read tools wrap their fetcher call in `strict_reads()`, causing `raise_if_strict(e)` at each swallow site to re-raise, which `handle_tool_errors` converts to `isError=true` with the real reason. Write tools remain unaffected (soft fallbacks preserved). `get_issue` enrichment failures are now reported in `include_errors` rather than silently dropped.

**Re-applying on upstream upgrade:**
1. Ensure `src/mcp_atlassian/utils/strict.py` exists.
2. In `error_handling.py`: verify `_wrap_with_strict_reads` is applied in both `tool()` call sites.
3. Grep `return \[\]` near `except Exception` in `projects.py`, `boards.py`, `sprints.py`, `field_options.py`, `fields.py` — each matching site must have `raise_if_strict(e)` before the `return`.
4. The AST guard test (`test_every_listed_site_calls_raise_if_strict`) will catch regressions.
5. Run `uv run pytest tests/unit/utils/test_strict.py tests/unit/jira/test_strict_reads.py tests/unit/servers/test_strict_read_tools.py`.

---

## Patch 13 — D17: Compact components and projects by default

**Linear:** D17 (2.3.0 plan item)
**Commit:** `f8700b0`
**Files changed:**
- `src/mcp_atlassian/utils/compact.py` (new) — `compact_components`, `compact_projects` pure helpers
- `src/mcp_atlassian/servers/jira.py` — `get_project_components` and `get_all_projects` gain `verbose: bool = False`; compact applied after existing uppercase/filter loops
- `tests/unit/utils/test_compact.py` (new) — 11 unit tests for compact helpers
- `tests/unit/servers/test_compact_tools.py` (new) — 4 server-level tests (default compact, verbose raw)

**Rationale:**
`get_project_components(PROJ)` returns 87,621 chars (~22k tokens); compact reduces to ~5,800 (93% savings). `get_all_projects` reduces from 48,709 to ~14,500 chars (70%). Default is compact; `verbose=True` returns the full Jira objects unchanged.

**Re-applying on upstream upgrade:**
1. Ensure `src/mcp_atlassian/utils/compact.py` exists.
2. In `servers/jira.py`: verify `compact_components` and `compact_projects` are applied after the existing uppercase/filter loops when `verbose=False`.
3. Run `uv run pytest tests/unit/utils/test_compact.py tests/unit/servers/test_compact_tools.py`.

---

## Patch 14 — D15: jira_save_attachments

**Linear:** D15 (2.3.0 plan item)
**Commits:** `3109acd` (initial), `f051297` (security hardening r2), `ff7d86b` (security hardening r3), `996887c` (pre-Task-10 batch — lexical chain check), `304cb98` (lexical symlink walk, junction test), `0092a10` (reject external junction into cwd), `6801469` (validate issue_key, normpath lexical target)
**Files changed:**
- `src/mcp_atlassian/jira/attachments.py` — new helpers (`_safe_filename`, `_unique_path`, `_stream_to_path`, `_normalise_started`, `_check_no_symlinks_in_chain`, `_check_dir_safe`, `_publish_no_overwrite`) and `save_issue_attachments` mixin
- `src/mcp_atlassian/servers/jira.py` — new `save_attachments` tool with `ToolError` for path violations; tagged `read`, no write meta
- `tests/unit/jira/test_save_attachments.py` (new) — 20+ tests

**Publish mechanism:** On success, `_stream_to_path` calls `_publish_no_overwrite(tmp, dest)`: on Windows `os.rename(tmp, dest)` (raises `FileExistsError` on collision); on POSIX `os.link(tmp, dest)` then `os.unlink(tmp)` (atomic, non-overwriting). On collision, a new unique name is chosen and retried up to 10 times.

**Temp-file ownership:** `tempfile.mkstemp` returns an open fd; `(st_dev, st_ino)` are recorded before the fd is transferred to `os.fdopen`. The `finally` block compares `lstat` on the path against the recorded inode before unlinking — if they don't match, the temp file is NOT deleted (another process owns it).

**Symlink/junction chain check:** `_check_no_symlinks_in_chain(cwd, lexical_target)` walks the LEXICAL (unresolved) path component-by-component from `cwd`, calling `os.lstat` on each component. Symlinks are rejected via `os.path.islink`; Windows reparse points (junctions) are rejected via `st.st_file_attributes & 0x400`. This check runs BEFORE `validate_safe_path` resolves away the symlinks, and again inside `_stream_to_path` before the temp file is created and before publish. `save_issue_attachments` now keeps the lexical target and passes it to `_stream_to_path`.

**Residual path-swap race:** Between the second chain check (before temp creation) and the actual write, an ancestor directory could be swapped for a symlink by a local attacker. Full handle-anchored writes are out of scope for this tool.

**Re-applying on upstream upgrade:**
1. Ensure `_check_no_symlinks_in_chain` uses the LEXICAL path (not resolved).
2. Ensure `save_issue_attachments` passes the unresolved `lexical` path to `_stream_to_path`.
3. Check `_publish_no_overwrite` — Windows: `os.rename`; POSIX: `os.link` + `os.unlink`.
4. Run `uv run pytest tests/unit/jira/test_save_attachments.py tests/unit/servers/test_jira_write_meta.py`.

---

## Patch 15 — D20a: Report ignored fields and reject status in update

**Linear:** D20a (2.3.0 plan item)
**Commits:** `5944080` (implementation), `403dc7a` (fix — wiring + status guard)
**Files changed:**
- `src/mcp_atlassian/jira/issues.py` — `_process_additional_fields` returns `list[dict]` of ignored fields; reports unknown fields and unformattable values; `create_issue` stores ignored_fields + assignee failures in `custom_fields`
- `src/mcp_atlassian/servers/jira.py` — `create_issue` and `update_issue` responses gain `ignored_fields` (always present, empty list when nothing was ignored); `update_issue` rejects `status` key in `additional_fields`; `return_fields` default changed from `"*all"` to `"key,summary,status,assignee"`
- `tests/unit/jira/test_issues_loud_writes.py` (new) — 4 tests
- `tests/unit/servers/test_jira_server.py` (updated) — `test_update_issue_default_return_fields` updated for new default

**Rationale:**
Previously, `additional_fields` that couldn't be resolved (unknown fields, format errors, unresolvable assignee) were silently discarded with only a log warning. Now they are reported in `ignored_fields` in the response. The `status` key in `additional_fields` is rejected with a clear pointer to `jira_transition_issue`. The compact default `return_fields` saves tokens on every update.

**Re-applying on upstream upgrade:**
1. Check `_process_additional_fields` in `jira/issues.py` — ensure it returns a list and appends to `ignored`.
2. Check `create_issue` in `jira/issues.py` — ensure `_assignee_ignored + ignored_fields` is stored in `custom_fields["ignored_fields"]`.
3. Check `update_issue` in `servers/jira.py` — ensure `status` key in `extra_fields` raises, and default is `"key,summary,status,assignee"`.
4. Run `uv run pytest tests/unit/jira/test_issues_loud_writes.py`.

---

## Patch 16 — D20b: Exact user resolution, dict assignee on create

**Linear:** D20b (2.3.0 plan item)
**Commits:** `cdd75de` (implementation), `996887c` (fix — multiple-match ambiguity + dict assignee identifier)
**Files changed:**
- `src/mcp_atlassian/jira/users.py` — `_lookup_user_directly`: limit raised to 10, picks exact match (case-insensitive name/key/email/displayName); `_lookup_user_by_permissions`: exact match required, raises ValueError naming candidates when no or multiple exact matches; `_resolve_server_dc_user_params`: limit raised to 10; `except ValueError: raise` added to let exact-match errors propagate
- `src/mcp_atlassian/jira/issues.py` — `create_issue`: JSON-object assignee string parsed and forwarded as-is (bypasses lookup), same as `assign_issue`/`update_issue`
- `tests/unit/jira/test_users_exact.py` (new) — 4 tests
- `tests/unit/jira/test_users.py` (updated) — limit assertions updated from 1 → 10; user dicts updated to have exact-match fields; 9 tests adjusted for new first-hit → exact-match behaviour

**Rationale:**
A user string that matches several people must not silently pick one (Review Focus 4). `{"name": …}` dict assignee must keep working unchanged (same path as `assign_issue`). Limit raised to 10 so a single request covers plausible synonym matches; exact match is then chosen from that wider pool.

**Re-applying on upstream upgrade:**
1. Check `_lookup_user_directly` — ensure `limit=10` and exact-match selection.
2. Check `_lookup_user_by_permissions` — ensure exact-match logic and `except ValueError: raise`.
3. Check `create_issue` in `jira/issues.py` — ensure JSON-dict assignee short-circuit.
4. Run `uv run pytest tests/unit/jira/test_users_exact.py tests/unit/jira/test_users.py`.

---

## Patch 17 — D21: DC-safe transition fields, trimmed reply

**Linear:** D21 (2.3.0 plan item)
**Commits:** `a13445b` (implementation), `996887c` (fix — option-field whitelist, text fields pass-through)
**Files changed:**
- `src/mcp_atlassian/jira/transitions.py` — `_sanitize_transition_fields`: DC assignee → `{name: ...}` (no lookup); Cloud keeps `_get_account_id`; plain string values wrapped as `{name: value}` for option-like fields; `transition_issue` re-fetches with `fields="key,summary,status,assignee"` and `comment_limit=0`
- `tests/unit/jira/test_transitions.py` — 4 new D21 tests; 2 existing `get_issue` assertions updated for new compact call signature

**Rationale:**
On Server/DC, transition assignee fields must use `{"name": ...}` not `accountId`. Resolution and similar option fields sent as plain strings need wrapping. The re-fetch was returning the full issue (description + all comments), wasting tokens after every status change.

**Re-applying on upstream upgrade:**
1. Check `_sanitize_transition_fields` in `jira/transitions.py` — ensure DC assignee path and string-to-name wrapping.
2. Check `transition_issue` return call — `fields="key,summary,status,assignee"`, `comment_limit=0`.
3. Run `uv run pytest tests/unit/jira/test_transitions.py`.

---

## Patch 19 — D22: Send worklog time as Jira string, validate input

**Linear:** D22 (2.3.0 plan item)
**Commits:** `31e9746` (implementation), `996887c` (fix — milliseconds preservation, exact started format)
**Files changed:**
- `src/mcp_atlassian/jira/worklog.py` — `_parse_time_spent` validates and returns the string; `add_worklog` sends `timeSpent` as string (not `timeSpentSeconds`); `_normalise_started` helper normalises ISO dates to Jira's `yyyy-MM-dd'T'HH:mm:ss.SSSZ` format
- `tests/unit/jira/test_worklog.py` — 5 new D22 tests; 8 existing tests updated

**Rationale:**
`"1.5h"` was silently logging 5 hours; `"90"` posted as 90 s; `"soon"` defaulted to 60 s. Sending `timeSpent` as a string lets Jira apply its working-day/week settings instead of our local constants.

**Re-applying on upstream upgrade:**
1. Check `_parse_time_spent` — must validate and return the string.
2. Check `add_worklog` — `worklog_data["timeSpent"]`, not `"timeSpentSeconds"`.
3. Run `uv run pytest tests/unit/jira/test_worklog.py`.

---

## Patch 20 — D23: Deterministic serialization of DEFAULT_READ_JIRA_FIELDS

**Upstream:** cherry-pick of upstream commit `0a5d242` (PR #1685)
**Commit:** `d47ae52`
**Files changed:**
- `src/mcp_atlassian/jira/issues.py` — serialize the default field set in sorted order
- `src/mcp_atlassian/jira/search.py` — same, for search field defaults
- `src/mcp_atlassian/servers/jira.py` — same, for tool-level defaults (descriptions are unchanged)
- `tests/unit/jira/test_constants.py`, `tests/unit/jira/test_issues.py`, `tests/unit/jira/test_search.py`, `tests/unit/servers/test_jira_server.py` — ordering assertions

**Rationale:**
`DEFAULT_READ_JIRA_FIELDS` is a set, so joining it produced a different field string between processes (hash randomisation). That made the tool-schema fingerprint and default field strings differ between processes started with different `PYTHONHASHSEED` values, which makes diffs and tests flaky. The fields are now joined from `sorted(...)`. `attachment` is deliberately not part of the defaults and `get_project_versions` is untouched.

**Re-applying on upstream upgrade:**
1. If upstream already contains PR #1685, drop this patch.
2. Otherwise grep for `",".join(DEFAULT_READ_JIRA_FIELDS)` (or equivalent) and wrap in `sorted(...)`.
3. Run `uv run pytest tests/unit/jira/test_constants.py tests/unit/jira/test_issues.py tests/unit/jira/test_search.py tests/unit/servers/test_jira_server.py`.

---

## Patch 21 — D24: jira_upload_attachment (hardened local-file upload)

**Commits:** `ef1c673` (tool + hardening), `8261ecd` (NTFS stream syntax rejection, final handle-path re-check)
**Files changed:**
- `src/mcp_atlassian/jira/attachments.py` — safe single-open upload helpers and `upload_attachment(s)` mixin methods; handles the Server/DC list-shaped upload response (id taken from the first element) and reports success correctly
- `src/mcp_atlassian/servers/jira.py` — new `upload_attachment` tool, tagged `write`, `meta=WRITE_TOOL_META`, `@check_write_access`
- `tests/unit/jira/test_attachments.py` — path-safety, size-cap, symlink/junction, Windows-hardening and response-shape tests
- `tests/unit/servers/test_jira_server.py` — tool-level tests
- `tests/unit/servers/test_jira_write_meta.py` — `EXPECTED_WRITE_COUNT` 25 -> 26
- `tests/unit/utils/test_toolsets.py` — Jira tool count +1

**Rationale:**
Uploading a local file on behalf of an agent is a data-exfiltration risk, so the tool is deliberately strict:
- Before the open: containment in the working directory, the dot-component policy (dotfiles and dot-directories blocked) and the symlink / Windows reparse-point (junction) chain walk all run on the lexical path.
- The file is then opened once. After the open, `S_ISREG`, an `(ino, dev)` match and the size cap are checked on the handle (all platforms).
- Windows only: the containment and dotfile policy are re-checked on the opened handle's final path (`GetFinalPathNameByHandleW`); 8.3 short names are expanded and then checked against the dotfile policy (not rejected outright); NTFS alternate data stream syntax and reserved device names are rejected.
- Size is capped at 50 MiB by default (override with `JIRA_UPLOAD_ATTACHMENTS_MAX_BYTES`); at most 20 files per call.

**Residual:** On POSIX, an ancestor directory swapped between the chain walk and the open is not caught (`O_NOFOLLOW` covers only the final component; exploiting this needs a concurrent same-user attacker). File growth after `fstat` is not capped while streaming. Hardlinks inside the working directory are not detected.

**Re-applying on upstream upgrade:**
1. If upstream adds its own upload tool, reconcile the path-safety rules rather than dropping them.
2. Verify the new write tool still carries `meta=WRITE_TOOL_META` and `@check_write_access`; update `EXPECTED_WRITE_COUNT` and the toolset count if needed.
3. Run `uv run pytest tests/unit/jira/test_attachments.py tests/unit/servers/test_jira_server.py tests/unit/servers/test_jira_write_meta.py tests/unit/utils/test_toolsets.py`.

---

## Patch 22 — D25: jira_whoami

**Commits:** `7a6dc1f`, `38b1455` (optional `include_email` parameter)
**Files changed:**
- `src/mcp_atlassian/jira/users.py` — `get_current_user()` calls `myself()` and returns a compact dict (name, key, account_id, display_name, email, active); errors propagate
- `src/mcp_atlassian/servers/jira.py` — new `whoami` read tool (`toolset:jira_users`) with one optional parameter, `include_email` (bool, default true); when false the `email` key is omitted. The parameter exists because zero-argument tools break OpenAI/LiteLLM gateways (every tool must have at least one input property, enforced by `test_schema_compatibility.py`)
- `tests/unit/jira/test_users.py`, `tests/unit/servers/test_jira_server.py` — new tests
- `tests/unit/utils/test_toolsets.py` — Jira tool count +1

**Rationale:**
Agents need to know which identity the server authenticates as (for "assigned to me" queries and for diagnosing permission errors) without fetching a full user object. The tool works on both Cloud (accountId) and Server/DC (name/key) and never swallows errors.

**Re-applying on upstream upgrade:**
1. Check `UsersMixin.get_current_user` and the `whoami` tool still exist; update the toolset tool count if needed.
2. Run `uv run pytest tests/unit/jira/test_users.py tests/unit/servers/test_jira_server.py tests/unit/utils/test_toolsets.py`.

---

## Patch 23 — D26: DC-safe jira_link_to_epic via Agile REST API

**Commits:** `7e0c75e`, `e4f8aa0` (key/issuetype hardening, docstring)
**Files changed:**
- `src/mcp_atlassian/jira/epics.py` — `link_issue_to_epic_dc()` validates both issue keys, checks the target is an Epic, then POSTs to `rest/agile/1.0/epic/{epic}/issue`; `link_issue_to_epic()` dispatches to it when not Cloud
- `src/mcp_atlassian/servers/jira.py` — `link_to_epic` tool uses the DC path on non-Cloud instances
- `tests/unit/jira/test_epics.py`, `tests/unit/servers/test_jira_server.py` — new tests

**Rationale:**
The generic path tried the `parent` field and guessed the Epic Link custom field, which fails or silently does nothing on Server/DC. On non-Cloud instances the Agile API is now used directly, with no field guessing, and HTTP errors propagate unchanged. Cloud behaviour is unchanged.

**Re-applying on upstream upgrade:**
1. Check that `link_issue_to_epic` still dispatches to `link_issue_to_epic_dc` when `config.is_cloud` is false, and that the `link_to_epic` tool does too.
2. Run `uv run pytest tests/unit/jira/test_epics.py tests/unit/servers/test_jira_server.py`.
