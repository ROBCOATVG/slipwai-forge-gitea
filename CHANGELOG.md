# Changelog

What changed in each release of gitea. Newest first, one entry per released version; the entry being
written lives in `changelog.d/` until `slipwai package version` assembles it.

## 1.0.2 — PATCH

**A Gitea that requires sign-in is recognised as a Gitea.** The keel finds this forge by asking a remote's
host `GET /api/v1/version` with no token, and only a 200 counted. A Gitea set to require sign-in answers that
with a 403, so it was never recognised: a project given such a remote had no forge recorded, nothing said so,
and its fleet built a slice before the first merge was refused with "no forge for <host>". A 403 on that path
now counts as well. A path Gitea does not have still answers 404, so the 403 is the API's own.

**Catch-up:** `slipwai forge install gitea` for this version. A project already made on such a host with no
forge recorded still needs `slipwai forge use gitea` once.

## 1.0.1 — PATCH

**The first release of the gitea forge.** 1.0.0 was withdrawn before it reached the chandlery: its tests
quoted a real self-hosted Gitea, account and project as stand-in data. They name none now; `scripts/forge.py`
is unchanged from 1.0.0, so everything 1.0.0's entry says it does, 1.0.1 does.

## 1.0.0

**Gitea ships as a forge package: `scripts/forge.py` at contract 1, over Gitea's API with `GITEA_TOKEN`.**
`describe` answers which forge, host, API and repository a remote names with no network; `ensure-repo` is
the keel's `ensure_gitea`, moved: only a 404 means the repository is not there, and then it is created
private with `main` under `/user/repos` when the token's login is the owner, else under
`/orgs/<owner>/repos`. `ci-runs` reads Gitea Actions' `/actions/runs` into the harbourmaster's shape. Every
request names itself (`slipwai-forge-gitea`), so a proxy that bans Python's default agent says so rather than
looking like a bad token. `forge.json` claims no host outright and probes `/api/v1/version` instead.

**Catch-up:** nothing; this is the first release of gitea.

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

