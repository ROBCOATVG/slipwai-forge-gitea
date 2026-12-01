# slipwai-forge-gitea

Gitea as a slipwai forge: a project's repository and its Actions CI on a Gitea you run, reached over its
API with a token from `GITEA_TOKEN` (Settings → Applications → Generate token). `slipwai forge install gitea`.

A Gitea has no host anybody knows in advance, so this forge claims none: the keel asks an https remote's
host `GET /api/v1/version`, and a 200 there is a Gitea.

## What is in it

| Part | Where |
|---|---|
| The manifest: the probe, `GITEA_TOKEN` as the credential, a stored identity, Actions under `.github/workflows` and `.gitea/workflows` | `forge.json` |
| `FORGE`: the script a project is given; it needs no tool | `slipwai_forge_gitea/__init__.py` |
| Every call to Gitea, standard library only, contract 1 | `scripts/forge.py` |
| What a Gitea answers, for the conformance suite's stand-in | `conformance/stand-in.json` |
| `scripts/forge.py` against a Gitea served on 127.0.0.1 | `tests/` |

## `scripts/forge.py`

Run from the repository's root; `--remote <url>` goes after the verb and stands in for `origin`. The API is
`<scheme>://<host>/api/v1`, by the scheme the remote was typed with (an ssh remote's is https).

| Verb | What it does |
|---|---|
| `describe` | `{"contract": 1, "forge", "host", "api", "repository", "identity", "ci", "capabilities"}`, with no network |
| `ensure-repo [--private]` | Only a 404 is "not there"; then it is created with `main` under `/user/repos` when the token's login is the owner, else `/orgs/<owner>/repos`. Prints `{"repository", "created"}` |
| `ci-runs --branch <b> --limit <n>` | Gitea Actions' `/actions/runs` (Gitea 1.24 or later) in the harbourmaster's shape |
| anything else contract 1 names | exit 3 at this version |

Exit codes: 0 done; 1 failed, one line on stderr ending in the fix; 2 usage; 3 not done here; 4 the Gitea
unreachable, or `GITEA_TOKEN` missing or refused. The token is read from the environment, never argv. Every
request sends `User-Agent: slipwai-forge-gitea`: a proxy in front of a self-hosted forge (Cloudflare's
`error code: 1010`) refuses Python's default agent, and that refusal looks like a bad token.

## Checking it

```sh
slipwai package check .
make test
```

CI runs both against the keel's `main`, on Linux and Windows, and the shared package conformance against
the newest published keel and `main`. Until the forge kind (slipwai#182) is in a published keel, the
published-keel row is red.
