#!/usr/bin/env python3
"""Gitea: the forge, as a project and a target ask it. Contract 1.

Run from the repository's root as `python3 scripts/forge.py <verb> [arguments] [--remote <url>]`. It reads
`origin` as typed (`git config --get remote.origin.url`, never an `insteadOf` rewrite), or the `--remote`
it is given, and prints JSON on stdout and nothing else there. The token comes from GITEA_TOKEN and never
from argv, where every process on the machine can read it.

The API is reached by the scheme the remote was typed with, `<scheme>://<host>/api/v1`, so a Gitea served
over plain HTTP is reached that way; an ssh remote's API is https on the same host. An ssh host that is not
the API's (`git-ssh.` beside `git.`) needs `--remote https://<host>/<owner>/<name>`.

The standard library only, one file, no `/dev/tty`: it runs inside a generated project, where no slipwai is
installed, on Linux, macOS and Windows under Git Bash.

Exit codes: 0 done; 1 failed, with one line on stderr ending in what fixes it; 2 usage; 3 this forge does
not do that; 4 the forge could not be reached or GITEA_TOKEN was missing or refused.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request

CONTRACT = 1
FORGE = "gitea"
TOKEN = "GITEA_TOKEN"
WHERE = "Settings > Applications > Generate token"
#: Facts about this forge, said here as `forge.json` says them: `describe` answers them with no network.
IDENTITY = "stored"
CI = {"dialect": "actions", "directory": ".github/workflows", "also": [".gitea/workflows"]}
CAPABILITIES: list[str] = []
#: The verbs contract 1 names that this package does not do yet. Each exits 3, which a caller reads as
#: "not here" — as `ensure_environments` has always been skipped on a Gitea.
NOT_HERE = ("failed-log", "set-variable", "set-secret", "ensure-environment", "dispatch", "oidc-subject")
#: Every request names itself. The default `Python-urllib/3.x` agent is a banned signature on proxies that
#: front a self-hosted forge — Cloudflare answers 403 with a body of `error code: 1010` before the forge sees
#: the request at all — and that refusal looks exactly like a bad token until the body is read.
USER_AGENT = "slipwai-forge-gitea"
#: An scp-like remote, `git@host:owner/name.git`, which has no scheme for `urlsplit` to read.
SCP = re.compile(r"^(?:[^@/]+@)?(?P<host>[^:/]+):(?P<path>[^/].*)$")
TIMEOUT = 30


class Refused(Exception):
    """A failure this script says in one line, with the exit code that classifies it."""

    def __init__(self, line: str, code: int = 1) -> None:
        super().__init__(line)
        self.code = code


def origin(given: str | None) -> str:
    """The remote this repository is on: the one given, or `origin` exactly as it was typed."""
    if given:
        return given
    try:
        said = subprocess.run(["git", "config", "--get", "remote.origin.url"], capture_output=True, text=True,
                              stdin=subprocess.DEVNULL, check=False)
    except OSError:
        said = None
    if said is None or said.returncode != 0 or not said.stdout.strip():
        raise Refused("this repository has no origin: git remote add origin <url>, or pass --remote <url>")
    return said.stdout.strip()


def parsed(remote: str) -> tuple[str, str, str]:
    """(scheme, host with any port, `owner/name`) of a remote, whichever of the three ways it is written."""
    split = urllib.parse.urlsplit(remote)
    if split.scheme in ("http", "https", "ssh") and split.hostname:
        scheme = split.scheme if split.scheme != "ssh" else "https"
        netloc = split.hostname + (f":{split.port}" if split.port and split.scheme != "ssh" else "")
        path = split.path
    elif match := SCP.match(remote):
        scheme, netloc, path = "https", match["host"], match["path"]
    else:
        raise Refused(f"{remote} is not a remote this forge reads: give an https or ssh URL with --remote <url>")
    path = path.strip("/")
    path = path[:-4] if path.endswith(".git") else path
    if path.count("/") != 1 or not all(path.split("/")):
        raise Refused(f"{remote} does not name owner/name on a Gitea: git remote set-url origin <url>")
    return scheme, netloc, path


def host_of(netloc: str) -> str:
    return urllib.parse.urlsplit(f"//{netloc}").hostname or netloc


def api_of(scheme: str, netloc: str) -> str:
    return f"{scheme}://{netloc}/api/v1"


def call(method: str, url: str, body: object | None = None) -> tuple[int, object]:
    """One request with the token, as (status, decoded JSON or None). A missing or refused token, and a host
    that cannot be reached, exit 4; any other status is the caller's to read."""
    token = os.environ.get(TOKEN, "")
    if not token:
        raise Refused(f"{TOKEN} is not set: make a token on the Gitea ({WHERE}) and export {TOKEN}", 4)
    data = None if body is None else json.dumps(body).encode("utf-8")
    request = urllib.request.Request(url, data=data, method=method, headers={
        "Authorization": f"token {token}", "Accept": "application/json", "Content-Type": "application/json",
        "User-Agent": USER_AGENT,
    })
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as answer:
            status, raw = answer.status, answer.read()
    except urllib.error.HTTPError as error:
        with error:
            status, raw = error.code, error.read()
        if status in (401, 403):
            text = raw.decode("utf-8", errors="replace")
            if "1010" in text:
                raise Refused(f"a proxy in front of the Gitea refused the request ({status}, {text.strip()[:80]}) "
                              f"before {TOKEN} was read: allow the {USER_AGENT} user agent there", 4) from None
            raise Refused(f"the Gitea refused {TOKEN} ({status}) for {method} {url}: make a new token "
                          f"({WHERE}) with repository read and write, and export {TOKEN}", 4) from None
    except (urllib.error.URLError, OSError) as error:
        reason = getattr(error, "reason", error)
        raise Refused(f"{url} could not be reached ({reason}): check the remote and the network", 4) from None
    try:
        return status, json.loads(raw.decode("utf-8")) if raw.strip() else None
    except (UnicodeDecodeError, ValueError):
        raise Refused(f"{url} answered {status} with something that is not JSON: is the remote a Gitea?") from None


def describe(remote: str) -> dict:
    """Which forge, which repository, and the facts about the forge. No network."""
    scheme, netloc, path = parsed(remote)
    return {"contract": CONTRACT, "forge": FORGE, "host": host_of(netloc), "api": api_of(scheme, netloc),
            "repository": path, "identity": IDENTITY, "ci": CI, "capabilities": CAPABILITIES}


def ensure_repo(remote: str, private: bool) -> dict:
    """The repository, created where the Gitea says it is not there. Only a 404 means that: anything else is
    no reason to try making what may exist, and is refused with nothing created.

    Created under `/user/repos` when the token's own login is the owner, else under `/orgs/<owner>/repos`,
    with `main` as its default branch."""
    scheme, netloc, path = parsed(remote)
    api, host = api_of(scheme, netloc), host_of(netloc)
    status, _ = call("GET", f"{api}/repos/{path}")
    if status == 200:
        return {"repository": path, "created": False}
    if status != 404:
        raise Refused(f"asking {host} for {path} answered {status}, which is not \"not there\", so nothing was "
                      f"created: check the remote is this Gitea's, then run it again")
    owner, name = path.split("/", 1)
    status, me = call("GET", f"{api}/user")
    login = me.get("login") if status == 200 and isinstance(me, dict) else None
    if not isinstance(login, str):
        raise Refused(f"{host} did not say whose {TOKEN} this is ({status}): give the token read:user, "
                      f"then run it again")
    where = "/user/repos" if login.casefold() == owner.casefold() else f"/orgs/{owner}/repos"
    status, _ = call("POST", f"{api}{where}", {"name": name, "private": private, "default_branch": "main"})
    if status not in (200, 201):
        raise Refused(f"{path} is not on {host} and could not be created (the Gitea answered {status}): "
                      f"create it, empty, then git push -u origin main")
    return {"repository": path, "created": True}


def workflow_of(run: dict) -> str:
    """A run's workflow, by its file: Gitea names a run's `path` (`verify.yml@refs/heads/main`), not the
    workflow's `name:`."""
    path = str(run.get("path") or "").split("@", 1)[0]
    return path.rsplit("/", 1)[-1] or str(run.get("display_title") or "?")


def ci_runs(remote: str, branch: str, limit: int) -> list[dict]:
    """The newest Actions runs on a branch, in the harbourmaster's shape, newest first.

    Gitea's `/actions/runs` speaks GitHub's words already (`status` is `completed` or another word,
    `conclusion` `success`, `failure`, `cancelled`, `skipped`), so they are passed through; a word the
    harbourmaster does not know it reads as "not a verdict"."""
    scheme, netloc, path = parsed(remote)
    query = urllib.parse.urlencode({"branch": branch, "limit": limit})
    status, said = call("GET", f"{api_of(scheme, netloc)}/repos/{path}/actions/runs?{query}")
    if status == 404:
        raise Refused(f"{path} or its Actions run list is not on {host_of(netloc)}: python3 scripts/forge.py "
                      f"ensure-repo, or a Gitea new enough to list runs (1.24)")
    runs = said.get("workflow_runs") if isinstance(said, dict) else None
    if status != 200 or not isinstance(runs, list):
        raise Refused(f"the run list for {path} answered {status}: try again, or read the runs on the Gitea")
    return [{"status": str(run.get("status") or ""), "conclusion": run.get("conclusion") or None,
             "headSha": run.get("head_sha"), "workflowName": workflow_of(run),
             "url": str(run.get("html_url") or run.get("url") or "")}
            for run in runs[:limit] if isinstance(run, dict)]


def arguments(argv: list[str]) -> tuple[str, dict[str, str]]:
    """The verb and its flags, or a usage refusal (exit 2). `--remote` may come anywhere after the verb."""
    usage = "forge.py <describe|ensure-repo|ci-runs> [--private] [--branch <b>] [--limit <n>] [--remote <url>]"
    if not argv:
        raise Refused(f"usage: {usage}", 2)
    verb, rest = argv[0], argv[1:]
    flags: dict[str, str] = {}
    while rest:
        word = rest.pop(0)
        if word == "--private":
            flags["private"] = "yes"
        elif word in ("--remote", "--branch", "--limit") and rest:
            flags[word[2:]] = rest.pop(0)
        else:
            raise Refused(f"{verb} does not take {word}: {usage}", 2)
    return verb, flags


def main(argv: list[str]) -> int:
    try:
        if argv[:1] and argv[0] in NOT_HERE:
            raise Refused(f"{FORGE} does not do {argv[0]} at this version; a caller skips it here", 3)
        verb, flags = arguments(argv)
        if verb not in ("describe", "ensure-repo", "ci-runs"):
            raise Refused(f"{verb} is not a verb of contract {CONTRACT}: describe, ensure-repo or ci-runs", 2)
        limit = flags.get("limit", "20")
        if not str(limit).isdigit() or int(limit) < 1:
            raise Refused("--limit is a whole number of runs, at least 1", 2)
        remote = origin(flags.get("remote"))
        if verb == "describe":
            said: object = describe(remote)
        elif verb == "ensure-repo":
            said = ensure_repo(remote, bool(flags.get("private")))
        else:
            said = ci_runs(remote, flags.get("branch", "main"), int(limit))
    except Refused as refused:
        print(f"forge.py: {refused}", file=sys.stderr)
        return refused.code
    print(json.dumps(said))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
