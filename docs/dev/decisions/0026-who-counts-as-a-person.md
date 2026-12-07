# 0026. Who counts as a person at the panel

- **Status:** Accepted
- **Date:** 2026-12-06
- **Links:** ADR 0005, 0019, 0024; #313

## Context
Many rules say "a person at the panel only": overrides, Restart (ADR 0019), map writes, and the owner-choice settings
in ADR 0024. In the code a person is actor `user`, and `main._actor` gave `user` to every request that wasn't an API
token. That includes a signed-in session (password or OIDC, the same session), every request when `PANEL_AUTH=off`
(the reverse proxy in front is trusted to sign people in), and the MCP server's own in-process calls (the gate's
`internal`). Those calls can't reach a command or a map write today, because the MCP route allowlist leaves them out;
but nothing stops a route opened to assistants later from passing a person-only check.

## Decision
- **A person is a signed-in session,** from the password or an OIDC provider, or any request when `PANEL_AUTH=off`
  (the proxy's sign-in stands in for the panel's; the log warns at start, and the docs say never on a shared network).
- **Never a person:** an API token of any scope, the MCP server (its in-process calls included), the scheduler, the
  guards, and a signed link. The in-process calls get actor `mcp`, not `user`.
- **Commands check the actor.** Routes that change settings or the map stay closed to tokens at the sign-in gate
  (`auth.TOKEN_WRITES`) and to assistants by the MCP route allowlist (`mcp_server.ROUTES`); opening one to either
  never makes the caller a person.

## Consequences
- An assistant reaching a newly opened route is held to the strict checks, as its own commands already are.
- With `PANEL_AUTH=off` anyone who can reach the panel is a person; that is the setting's meaning and stays its risk.

## Enforced by
`app/main.py` (`_actor`), `app/auth.py` (`Auth.who`, `TOKEN_WRITES`), `app/mcp_server.py` (`ROUTES`);
`tests/test_auth.py` `test_the_mcp_servers_in_process_call_asks_for_commands_as_mcp_not_a_person`,
`test_a_token_asks_for_commands_as_a_token_and_a_person_as_a_user`,
`test_with_sign_in_off_the_panel_treats_callers_as_before`, `test_internal_calls_from_the_mcp_server_pass`.
