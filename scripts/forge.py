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

A secret (`set-secret`) is read from standard input and sent in a request's body: it is never in argv,
never in a URL, and never in anything this script prints.

Gitea has no deployment environments and no OIDC issuer a cloud can trust, so `ensure-environment` and
`oidc-subject` exit 3 (a caller skips them, as `ensure_environments` was always skipped on a Gitea), and so
does `--environment` on a variable or a secret.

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
CAPABILITIES = ["dispatch", "failed-log", "secrets", "variables"]
#: The verbs contract 1 names that Gitea has nothing for. Each exits 3, which a caller reads as "not here" —
#: as `ensure_environments` has always been skipped on a Gitea.
NOT_HERE = ("ensure-environment", "oidc-subject")
#: Each verb of contract 1 done here: how many words it takes before its flags, and the flags it takes.
#: `--remote` is taken by every verb; `--input` may be given more than once.
VERBS: dict[str, tuple[int, tuple[str, ...]]] = {
    "describe": (0, ()),
    "ensure-repo": (0, ("--private",)),
    "ci-runs": (0, ("--branch", "--limit")),
    "failed-log": (0, ("--url",)),
    "set-variable": (2, ("--environment",)),
    "set-secret": (1, ("--environment",)),
    "dispatch": (1, ("--ref", "--input")),
}
#: Flags that stand alone; every other flag takes the word after it.
SWITCHES = ("--private",)
#: What a variable or secret may be called, and so what reaches a URL as a name.
NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
#: The run a run's URL names: `https://<gitea>/owner/name/actions/runs/<n>`, with or without more after.
RUN_ID = re.compile(r"/runs/(\d+)(?:/|$|\?|#)")
#: A job's conclusion that is a failure, by the harbourmaster's `RED`.
RED = ("failure", "timed_out", "startup_failure")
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


def call(method: str, url: str, body: object | None = None, as_text: bool = False) -> tuple[int, object]:
    """One request with the token, as (status, decoded JSON or None; or the body as text where `as_text`). A
    missing or refused token, and a host that cannot be reached, exit 4; any other status is the caller's to
    read. Nothing here prints the body it sent, which may hold a secret."""
    token = os.environ.get(TOKEN, "")
    if not token:
        raise Refused(f"{TOKEN} is not set: make a token on the Gitea ({WHERE}) and export {TOKEN}", 4)
    data = None if body is None else json.dumps(body).encode("utf-8")
    request = urllib.request.Request(url, data=data, method=method, headers={
        "Authorization": f"token {token}", "Accept": "text/plain" if as_text else "application/json",
        "Content-Type": "application/json",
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
    if as_text:
        return status, raw.decode("utf-8", errors="replace") if status == 200 else None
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


def failed_log(remote: str, url: str) -> str:
    """The failed jobs' logs of the run a URL names, each under a line naming its job, as text.

    Gitea Actions' `/actions/runs/<run>/jobs` and `/actions/jobs/<id>/logs` (Gitea 1.24 or later). A Gitea
    that has neither answers 404, and that is exit 3: this Gitea cannot give a log over its API, and the
    mender goes on without one."""
    scheme, netloc, path = parsed(remote)
    run = RUN_ID.search(url)
    if not run:
        raise Refused(f"{url} names no run: give the run's URL, .../actions/runs/<n>", 2)
    api = f"{api_of(scheme, netloc)}/repos/{path}/actions"
    status, said = call("GET", f"{api}/runs/{run.group(1)}/jobs")
    if status == 404:
        raise Refused(f"{host_of(netloc)} gives no job list for run {run.group(1)} of {path} over its API: read "
                      f"the log at {url}, or a Gitea new enough to give it (1.24)", 3)
    jobs = said.get("jobs") if isinstance(said, dict) else None
    if status != 200 or not isinstance(jobs, list):
        raise Refused(f"the job list of run {run.group(1)} of {path} answered {status}: read the log at {url}")
    red = [job for job in jobs if isinstance(job, dict)
           and (job.get("conclusion") in RED or job.get("status") in RED)]
    if not red:
        raise Refused(f"run {run.group(1)} of {path} has no failed job, so there is no failed log: read it at "
                      f"{url}")
    logs = []
    for job in red:
        status, log = call("GET", f"{api}/jobs/{job.get('id')}/logs", as_text=True)
        if status == 404:
            raise Refused(f"{host_of(netloc)} gives no job log over its API: read the log at {url}, or a Gitea "
                          f"new enough to give it (1.24)", 3)
        if status != 200 or not isinstance(log, str):
            raise Refused(f"the log of job {job.get('name') or job.get('id')} answered {status}: read it at {url}")
        logs.append(f"== {job.get('name') or job.get('id')} ==\n{log}")
    return "\n".join(log if log.endswith("\n") else f"{log}\n" for log in logs)


def checked_name(name: str, what: str) -> str:
    if not NAME.match(name):
        raise Refused(f"{name!r} is not a {what} name Gitea takes: letters, digits and _, not first a digit", 2)
    return name


def no_environment(environment: str | None) -> None:
    if environment:
        raise Refused(f"Gitea has no environments, so nothing can be set on {environment}: set it on the "
                      f"repository, without --environment", 3)


def set_variable(remote: str, name: str, value: str, environment: str | None) -> dict:
    """An Actions variable on the repository: created with POST, updated with PUT, and the GET says which,
    as aws's `configure_gitea` did."""
    no_environment(environment)
    scheme, netloc, path = parsed(remote)
    at = f"{api_of(scheme, netloc)}/repos/{path}/actions/variables/{checked_name(name, 'variable')}"
    found, _ = call("GET", at)
    status, _ = call("PUT" if found == 200 else "POST", at, {"name": name, "value": value})
    if status not in (200, 201, 204):
        raise Refused(f"setting variable {name} on {path} answered {status}: give {TOKEN} repository write, or "
                      f"set it under the repository's Settings > Actions > Variables")
    return {}


def secret_value() -> str:
    """The secret, from standard input; one line ending is dropped, as `echo` adds one. Never a terminal:
    this script reads no `/dev/tty`, and a prompt nobody answers is a hung bootstrap."""
    if sys.stdin is None or sys.stdin.isatty():
        raise Refused("set-secret reads the value from standard input: printf %s \"$VALUE\" | python3 "
                      "scripts/forge.py set-secret <NAME>", 2)
    value = sys.stdin.read()
    value = value[:-2] if value.endswith("\r\n") else value[:-1] if value.endswith("\n") else value
    if not value:
        raise Refused("set-secret was given no value on standard input: pipe the value in, never in argv", 2)
    return value


def set_secret(remote: str, name: str, environment: str | None) -> dict:
    """An Actions secret on the repository, the value in the request's body and nowhere else."""
    no_environment(environment)
    scheme, netloc, path = parsed(remote)
    at = f"{api_of(scheme, netloc)}/repos/{path}/actions/secrets/{checked_name(name, 'secret')}"
    status, _ = call("PUT", at, {"data": secret_value()})
    if status not in (200, 201, 204):
        raise Refused(f"setting secret {name} on {path} (value withheld) answered {status}: give {TOKEN} "
                      f"repository write, or set it under the repository's Settings > Actions > Secrets")
    return {}


def dispatch(remote: str, workflow: str, ref: str | None, inputs: list[str]) -> dict:
    """Start a workflow, as aws's `deploy.py` promote does: POST to its `dispatches`, on `--ref` or `main`."""
    scheme, netloc, path = parsed(remote)
    given: dict[str, str] = {}
    for one in inputs:
        key, _, value = one.partition("=")
        if not key or "=" not in one:
            raise Refused(f"--input {one} is not key=value", 2)
        given[key] = value
    named = urllib.parse.quote(workflow, safe="")
    status, said = call("POST", f"{api_of(scheme, netloc)}/repos/{path}/actions/workflows/{named}/dispatches",
                        {"ref": ref or "main", "inputs": given})
    if status not in (200, 201, 204):
        message = said.get("message") if isinstance(said, dict) else None
        detail = f" ({str(message)[:200]})" if message else ""
        raise Refused(f"starting {workflow} on {path} answered {status}{detail}: {workflow} must be on "
                      f"{ref or 'main'} with a workflow_dispatch trigger, and {TOKEN} needs repository write")
    return {}


def arguments(argv: list[str]) -> tuple[str, list[str], dict[str, str], list[str]]:
    """The verb, its words, its flags and its `--input`s, or a usage refusal (exit 2). Flags and `--remote`
    may come anywhere after the verb; after `--`, every word is one of the verb's own."""
    usage = f"forge.py <{'|'.join(VERBS)}> [words] [flags] [--remote <url>], each verb's as the README says"
    if not argv:
        raise Refused(f"usage: {usage}", 2)
    verb, rest = argv[0], argv[1:]
    if verb not in VERBS:
        raise Refused(f"{verb} is not a verb of contract {CONTRACT}: {', '.join(VERBS)}", 2)
    count, takes = VERBS[verb]
    words: list[str] = []
    flags: dict[str, str] = {}
    inputs: list[str] = []
    ended = False
    while rest:
        word = rest.pop(0)
        if ended or not word.startswith("--"):
            words.append(word)
        elif word == "--":
            ended = True
        elif word in SWITCHES and word in takes:
            flags[word[2:]] = "yes"
        elif word in (*takes, "--remote") and rest:
            if word == "--input":
                inputs.append(rest.pop(0))
            else:
                flags[word[2:]] = rest.pop(0)
        else:
            raise Refused(f"{verb} does not take {word}: {usage}", 2)
    if len(words) != count:
        raise Refused(f"{verb} takes {count} word{'s' if count != 1 else ''} before its flags, not {len(words)}: "
                      f"{usage}", 2)
    return verb, words, flags, inputs


def run(argv: list[str]) -> object:
    """The verb, done: JSON for every verb but `failed-log`, whose answer is the log as text."""
    if argv[:1] and argv[0] in NOT_HERE:
        raise Refused(f"{FORGE} has nothing for {argv[0]}: no environments and no OIDC issuer; a caller skips "
                      f"it here", 3)
    verb, words, flags, inputs = arguments(argv)
    limit = flags.get("limit", "20")
    if not str(limit).isdigit() or int(limit) < 1:
        raise Refused("--limit is a whole number of runs, at least 1", 2)
    if verb == "failed-log" and not flags.get("url"):
        raise Refused("failed-log takes --url <run url>", 2)
    remote = origin(flags.get("remote"))
    if verb == "describe":
        return describe(remote)
    if verb == "ensure-repo":
        return ensure_repo(remote, bool(flags.get("private")))
    if verb == "ci-runs":
        return ci_runs(remote, flags.get("branch", "main"), int(limit))
    if verb == "failed-log":
        return failed_log(remote, flags["url"])
    if verb == "set-variable":
        return set_variable(remote, words[0], words[1], flags.get("environment"))
    if verb == "set-secret":
        return set_secret(remote, words[0], flags.get("environment"))
    return dispatch(remote, words[0], flags.get("ref"), inputs)


def main(argv: list[str]) -> int:
    try:
        said = run(argv)
    except Refused as refused:
        print(f"forge.py: {refused}", file=sys.stderr)
        return refused.code
    if isinstance(said, str):
        sys.stdout.write(said)
    else:
        print(json.dumps(said))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
