MINOR

**`scripts/forge.py` sets a Gitea's Actions variables and secrets, starts a workflow and reads a failed run's
log, so a target asks the forge instead of carrying its own Gitea code.** `set-variable` reads
`/actions/variables/<NAME>` and creates it with POST or updates it with PUT, as aws's `configure_gitea` did;
`set-secret` takes the value on standard input and PUTs it as `{"data": …}`, so it is never in argv, a URL or a
printed line; `dispatch <workflow> [--ref r] [--input k=v]` POSTs to the workflow's `dispatches`, on `main`
where no ref is given, as aws's promote did. `failed-log --url <run url>` reads the run's jobs and prints each
failed job's log under its name, which is what the mender reads; a Gitea older than 1.24, which cannot give
them over its API, exits 3 and says so. `ensure-environment`, `oidc-subject` and `--environment` exit 3:
Gitea has neither environments nor an OIDC issuer. `forge.json` now claims `dispatch`, `failed-log`, `secrets`
and `variables`.

**Catch-up:** nothing; a target starts asking for these verbs from its own release (forge plan 26.3b, 26.3c).
