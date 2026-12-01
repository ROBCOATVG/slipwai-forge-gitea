MINOR

**Gitea ships as a forge package: `scripts/forge.py` at contract 1, over Gitea's API with `GITEA_TOKEN`.**
`describe` answers which forge, host, API and repository a remote names with no network; `ensure-repo` is
the keel's `ensure_gitea`, moved: only a 404 means the repository is not there, and then it is created
private with `main` under `/user/repos` when the token's login is the owner, else under
`/orgs/<owner>/repos`. `ci-runs` reads Gitea Actions' `/actions/runs` into the harbourmaster's shape. Every
request names itself (`slipwai-forge-gitea`), so a proxy that bans Python's default agent says so rather than
looking like a bad token. `forge.json` claims no host outright and probes `/api/v1/version` instead.

**Catch-up:** nothing; this is the first release of gitea.
