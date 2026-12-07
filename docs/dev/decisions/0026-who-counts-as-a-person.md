# 0026. Who counts as a person at the panel

- **Status:** Proposed
- **Date:** 2026-12-06
- **Links:** ADR 0005, 0019, 0024; #313

## Context
Many rules say "a person at the panel only": overrides, Restart (ADR 0019), map writes, and the owner-choice settings
in ADR 0024. In the code a person is actor `user`, and `main._actor` gives `user` to every request that isn't an API
token. That includes a signed-in session (password or OIDC, the same session), every request when `PANEL_AUTH=off`
(the reverse proxy in front is trusted to sign people in), and the MCP server's own in-process calls (the gate's
`internal`). Those calls can't reach a command or a map write today, because the MCP route allowlist leaves them out;
but nothing stops a route opened to assistants later from passing a person-only check.

## Decision
- **A person is a signed-in session,** from the password or an OIDC provider, or any request when `PANEL_AUTH=off`
  (the proxy's sign-in stands in for the panel's; the log warns at start, and the docs say never on a shared network).
- **Never a person:** an API token of any scope, the MCP server (its in-process calls included), the scheduler, the
  guards, and a signed link. The in-process calls get actor `mcp`, not `user`.
- **Person-only rules check the actor, not the route.** A route may add its own limits; it can't make a non-person
  pass.

## Consequences
- An assistant reaching a newly opened route is held to the strict checks, as its own commands already are.
- With `PANEL_AUTH=off` anyone who can reach the panel is a person; that is the setting's meaning and stays its risk.

## Enforced by
To be built: `app/main.py` (`_actor` maps `internal` to `mcp`), `tests/test_auth.py` (a test that the in-process
call is not a person).
