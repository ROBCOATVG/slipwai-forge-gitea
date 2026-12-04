"""`scripts/forge.py` against a Gitea stand-in served on this machine: what the keel's `trunk_remote.ensure_gitea`
did, moved here (forge plan 26.1c), what aws's `configure_gitea` and promote did for a target (26.3a), and held
to contract 1's JSON and exit codes.

A project was given a remote on a self-hosted Gitea, and only GitHub was ever
created on: the push found no repository, and the fleet cast off onto it waited on its first claim. These are
the cases that fixed it, asked of the script a project is now given rather than of the keel.

Standard library only, as the script is: no keel, no account, no network beyond 127.0.0.1.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "forge.py"
TOKEN = "t0ken"
TOKEN_ENV = "GITEA_TOKEN"


class Gitea(BaseHTTPRequestHandler):
    """A Gitea that holds the repositories in `have`, says the token is `me`'s, and records every request."""

    have: set[str] = set()
    login = "me"
    refuse: tuple[int, str] | None = None
    repo_status: int | None = None
    runs: list[dict] = []
    seen: list[tuple[str, str, dict | None, dict[str, str]]] = []
    variables: dict[str, Any] = {}
    secrets: dict[str, Any] = {}
    #: A run's jobs, and each job's log; `logs` None is a Gitea too old to give them.
    jobs: list[dict] | None = []
    logs: dict[int, str] = {}
    dispatched: int = 204

    def reply(self, status: int, body: object | str | None) -> None:
        data = body.encode() if isinstance(body, str) else b"" if body is None else json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def answer(self) -> None:
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(length)) if length else None
        cls = type(self)
        cls.seen.append((self.command, self.path, body, dict(self.headers)))
        if cls.refuse:
            return self.reply(*cls.refuse)
        if self.headers.get("Authorization") != f"token {TOKEN}":
            return self.reply(401, {"message": "token is required"})
        path = self.path.split("?", 1)[0]
        if path == "/api/v1/user":
            return self.reply(200, {"login": cls.login})
        if self.command == "GET" and path.endswith("/actions/runs"):
            return self.reply(200, {"total_count": len(cls.runs), "workflow_runs": cls.runs})
        if "/actions/variables/" in path:
            name = path.rsplit("/", 1)[-1]
            if self.command == "GET":
                found = name in cls.variables
                return self.reply(200 if found else 404, {"name": name, "data": cls.variables.get(name)})
            if (self.command == "POST") == (name in cls.variables):
                return self.reply(409 if self.command == "POST" else 404, {"message": "wrong verb"})
            cls.variables[name] = (body or {}).get("value")
            return self.reply(201 if self.command == "POST" else 204, None)
        if self.command == "PUT" and "/actions/secrets/" in path:
            cls.secrets[path.rsplit("/", 1)[-1]] = (body or {}).get("data")
            return self.reply(201, None)
        if self.command == "POST" and path.endswith("/dispatches"):
            return self.reply(cls.dispatched, None if cls.dispatched == 204 else {"message": "workflow not found"})
        if self.command == "GET" and path.endswith("/jobs") and "/actions/runs/" in path:
            if cls.jobs is None:
                return self.reply(404, {"message": "not found"})
            return self.reply(200, {"total_count": len(cls.jobs), "jobs": cls.jobs})
        if self.command == "GET" and path.endswith("/logs") and "/actions/jobs/" in path:
            log = cls.logs.get(int(path.split("/")[-2]))
            return self.reply(200, log) if log is not None else self.reply(404, {"message": "no log"})
        if self.command == "GET" and path.startswith("/api/v1/repos/"):
            if cls.repo_status:
                return self.reply(cls.repo_status, {"message": "no"})
            name = path.removeprefix("/api/v1/repos/")
            return self.reply(200, {"full_name": name}) if name in cls.have else self.reply(404, {"message": "nope"})
        if self.command == "POST" and (path == "/api/v1/user/repos" or path.startswith("/api/v1/orgs/")):
            owner = cls.login if path == "/api/v1/user/repos" else path.split("/")[4]
            made = f"{owner}/{(body or {}).get('name')}"
            cls.have.add(made)
            return self.reply(201, {"full_name": made})
        return self.reply(404, {"message": f"no route {self.command} {path}"})

    do_GET = do_POST = do_PUT = answer

    def log_message(self, *_: object) -> None:
        return


class ForgeTest(unittest.TestCase):
    def setUp(self) -> None:
        Gitea.have, Gitea.login, Gitea.refuse, Gitea.repo_status = set(), "me", None, None
        Gitea.runs, Gitea.seen = [], []
        Gitea.variables, Gitea.secrets, Gitea.jobs, Gitea.logs, Gitea.dispatched = {}, {}, [], {}, 204
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Gitea)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.env = {**os.environ, TOKEN_ENV: TOKEN, "NO_PROXY": "127.0.0.1", "no_proxy": "127.0.0.1"}

    def forge(self, *argv: str, remote: str | None = "me/demo", stdin: str = "") -> tuple[int, Any, str]:
        """`forge.py` run as the toolkit runs it; its exit, its stdout as JSON (or the text), and its stderr."""
        given = ("--remote", f"{self.base}/{remote}.git") if remote else ()
        done = subprocess.run([sys.executable, str(SCRIPT), *argv, *given], cwd=self.dir.name, env=self.env,
                              input=stdin, capture_output=True, text=True, timeout=60, check=False)
        try:
            out: Any = json.loads(done.stdout) if done.stdout.strip() else None
        except ValueError:
            out = done.stdout
        return done.returncode, out, done.stderr

    def posts(self) -> list[str]:
        return [path for method, path, _, _ in Gitea.seen if method == "POST"]

    def test_a_repository_that_is_not_there_is_created_private_with_main_under_the_user(self) -> None:
        code, out, err = self.forge("ensure-repo", "--private")
        self.assertEqual(code, 0, err)
        self.assertEqual(out, {"repository": "me/demo", "created": True})
        posted = [(path, body) for method, path, body, _ in Gitea.seen if method == "POST"]
        self.assertEqual(posted, [("/api/v1/user/repos", {"name": "demo", "private": True, "default_branch": "main"})])
        self.assertIn("me/demo", Gitea.have)

    def test_a_repository_owned_by_someone_else_is_created_under_that_organisation(self) -> None:
        code, out, err = self.forge("ensure-repo", "--private", remote="crew/demo")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.posts(), ["/api/v1/orgs/crew/repos"])

    def test_the_owner_is_matched_to_the_login_whatever_its_case(self) -> None:
        Gitea.login = "Some.Owner"
        self.assertEqual(self.forge("ensure-repo", "--private", remote="some.owner/repo")[0], 0)
        self.assertEqual(self.posts(), ["/api/v1/user/repos"])

    def test_a_repository_that_is_there_is_not_created(self) -> None:
        Gitea.have = {"me/demo"}
        code, out, err = self.forge("ensure-repo", "--private")
        self.assertEqual((code, out), (0, {"repository": "me/demo", "created": False}), err)
        self.assertEqual(self.posts(), [])

    def test_only_a_404_means_not_there(self) -> None:
        """A proxy in the way, or a forge having a bad minute, is no reason to try making what may exist."""
        Gitea.repo_status = 500
        code, out, err = self.forge("ensure-repo", "--private")
        self.assertEqual((code, out), (1, None))
        self.assertIn("nothing was", err)
        self.assertEqual(self.posts(), [])
        self.assertEqual(len(err.strip().splitlines()), 1)

    def test_with_no_token_nothing_is_asked_and_the_refusal_names_it(self) -> None:
        del self.env[TOKEN_ENV]
        code, out, err = self.forge("ensure-repo", "--private")
        self.assertEqual((code, out), (4, None))
        self.assertIn("GITEA_TOKEN", err)
        self.assertEqual(Gitea.seen, [])

    def test_a_refused_token_exits_4_naming_it(self) -> None:
        self.env[TOKEN_ENV] = "wrong"
        code, _, err = self.forge("ensure-repo", "--private")
        self.assertEqual(code, 4)
        self.assertIn("GITEA_TOKEN", err)
        self.assertEqual(self.posts(), [])

    def test_a_proxy_refusing_the_user_agent_is_said_as_that_and_not_as_a_bad_token(self) -> None:
        Gitea.refuse = (403, "error code: 1010")
        code, _, err = self.forge("ensure-repo")
        self.assertEqual(code, 4)
        self.assertIn("user agent", err)

    def test_every_request_names_itself_and_carries_the_token_only_in_a_header(self) -> None:
        self.forge("ensure-repo", "--private")
        self.assertTrue(Gitea.seen)
        for _, path, _, headers in Gitea.seen:
            self.assertEqual(headers.get("User-Agent"), "slipwai-forge-gitea")
            self.assertNotIn(TOKEN, path)

    def test_a_gitea_that_cannot_be_reached_exits_4(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        code, _, err = self.forge("ensure-repo")
        self.assertEqual(code, 4)
        self.assertIn("could not be reached", err)

    def test_describe_asks_nothing_and_reads_every_way_a_remote_is_written(self) -> None:
        del self.env[TOKEN_ENV]
        for remote, api in (("https://git.example/me/demo.git", "https://git.example/api/v1"),
                            ("git@git.example:me/demo.git", "https://git.example/api/v1"),
                            ("ssh://git@git.example:2222/me/demo", "https://git.example/api/v1"),
                            ("http://git.example:3000/me/demo", "http://git.example:3000/api/v1")):
            code, out, err = self.forge("describe", "--remote", remote, remote=None)
            self.assertEqual(code, 0, err)
            self.assertEqual((out["repository"], out["host"], out["api"]), ("me/demo", "git.example", api))
            self.assertEqual((out["contract"], out["forge"], out["identity"]), (1, "gitea", "stored"))
        self.assertEqual(Gitea.seen, [])

    def test_ci_runs_reads_actions_in_the_harbourmaster_s_shape(self) -> None:
        Gitea.runs = [{"status": "completed", "conclusion": "success", "head_sha": "a" * 40,
                       "path": "verify.yml@refs/heads/main", "html_url": "https://g/me/demo/actions/runs/2"},
                      {"status": "in_progress", "conclusion": "", "head_sha": "b" * 40,
                       "path": ".gitea/workflows/deploy.yml@refs/heads/main", "url": "https://g/api/runs/1"}]
        code, out, err = self.forge("ci-runs", "--branch", "main", "--limit", "5")
        self.assertEqual(code, 0, err)
        self.assertEqual(out, [
            {"status": "completed", "conclusion": "success", "headSha": "a" * 40, "workflowName": "verify.yml",
             "url": "https://g/me/demo/actions/runs/2"},
            {"status": "in_progress", "conclusion": None, "headSha": "b" * 40, "workflowName": "deploy.yml",
             "url": "https://g/api/runs/1"}])
        self.assertIn("branch=main", Gitea.seen[0][1])

    def test_what_gitea_has_nothing_for_exits_3_and_one_not_in_the_contract_exits_2(self) -> None:
        argv: tuple[str, ...]
        for argv in (("ensure-environment", "production"), ("oidc-subject",),
                     ("set-variable", "A", "1", "--environment", "production")):
            self.assertEqual(self.forge(*argv)[:2], (3, None), argv)
        for argv in (("no-such-verb",), ("ci-runs", "--limit", "many"), ("failed-log",), ("dispatch",),
                     ("failed-log", "--url", "https://g/me/demo/pulls/3"), ("set-variable", "bad-name", "1"),
                     ("set-secret", "A"), ("dispatch", "x.yml", "--input", "novalue"), ("set-variable", "A")):
            self.assertEqual(self.forge(*argv)[:2], (2, None), argv)
        self.assertEqual(Gitea.seen, [])

    def test_describe_agrees_with_the_manifest(self) -> None:
        manifest = json.loads((SCRIPT.parent.parent / "forge.json").read_text(encoding="utf-8"))
        _, out, _ = self.forge("describe")
        self.assertEqual(out["ci"], {"dialect": "actions", "directory": ".github/workflows",
                                     "also": [".gitea/workflows"]})
        self.assertEqual((out["ci"], out["identity"], sorted(out["capabilities"])),
                         (manifest["ci"], manifest["identity"], sorted(manifest["capabilities"])))

    def test_the_probe_takes_a_gitea_that_requires_sign_in_for_one(self) -> None:
        """A Gitea that requires sign-in answers its API with a 403 where no token is sent, and the keel's
        probe sends none: read as "not a Gitea", no forge was recorded and the first merge was refused."""
        probe = json.loads((SCRIPT.parent.parent / "forge.json").read_text(encoding="utf-8"))["probe"]
        self.assertEqual(probe["path"], "/api/v1/version")
        self.assertEqual(sorted(probe["status"]), [200, 403])
        self.assertNotIn(404, probe["status"], "what a host that is not a Gitea answers")

    def test_failed_log_is_each_failed_job_s_log_under_its_name(self) -> None:
        Gitea.jobs = [{"id": 7, "name": "build", "status": "completed", "conclusion": "success"},
                      {"id": 8, "name": "test", "status": "completed", "conclusion": "failure"}]
        Gitea.logs = {7: "fine\n", 8: "FAIL: test_x\n"}
        code, out, err = self.forge("failed-log", "--url", "https://g/me/demo/actions/runs/12")
        self.assertEqual((code, out), (0, "== test ==\nFAIL: test_x\n"), err)
        self.assertEqual([path for _, path, _, _ in Gitea.seen],
                         ["/api/v1/repos/me/demo/actions/runs/12/jobs", "/api/v1/repos/me/demo/actions/jobs/8/logs"])

    def test_a_gitea_that_cannot_give_job_logs_exits_3_saying_so(self) -> None:
        Gitea.jobs = None
        code, out, err = self.forge("failed-log", "--url", "https://g/me/demo/actions/runs/12")
        self.assertEqual((code, out), (3, None))
        self.assertIn("1.24", err)
        Gitea.jobs = [{"id": 9, "name": "test", "conclusion": "failure"}]
        self.assertEqual(self.forge("failed-log", "--url", "https://g/me/demo/actions/runs/12")[0], 3)

    def test_a_run_with_no_failed_job_has_no_failed_log(self) -> None:
        Gitea.jobs = [{"id": 7, "name": "build", "conclusion": "success"}]
        code, out, err = self.forge("failed-log", "--url", "https://g/me/demo/actions/runs/12")
        self.assertEqual((code, out), (1, None))
        self.assertEqual(len(err.strip().splitlines()), 1)

    def test_set_variable_creates_with_post_and_updates_with_put(self) -> None:
        self.assertEqual(self.forge("set-variable", "AWS_REGION", "eu-west-2")[:2], (0, {}))
        self.assertEqual(self.forge("set-variable", "AWS_REGION", "us-east-1")[:2], (0, {}))
        self.assertEqual(Gitea.variables, {"AWS_REGION": "us-east-1"})
        at = "/api/v1/repos/me/demo/actions/variables/AWS_REGION"
        self.assertEqual([(method, path) for method, path, _, _ in Gitea.seen],
                         [("GET", at), ("POST", at), ("GET", at), ("PUT", at)])

    def test_a_secret_goes_from_stdin_into_the_body_and_nowhere_else(self) -> None:
        secret = "s3cr3t-value-never-shown"
        code, out, err = self.forge("set-secret", "DEPLOY_KEY", stdin=secret + "\n")
        self.assertEqual((code, out), (0, {}), err)
        self.assertEqual(Gitea.secrets, {"DEPLOY_KEY": secret})
        self.assertEqual([(method, path) for method, path, _, _ in Gitea.seen],
                         [("PUT", "/api/v1/repos/me/demo/actions/secrets/DEPLOY_KEY")])
        self.assertNotIn(secret, err)
        Gitea.refuse = (500, '{"message": "boom"}')
        code, out, err = self.forge("set-secret", "DEPLOY_KEY", stdin=secret)
        self.assertEqual(code, 1)
        self.assertIn("value withheld", err)
        self.assertNotIn(secret, err + str(out))
        for _, path, _, headers in Gitea.seen:
            self.assertNotIn(secret, path + json.dumps(headers))

    def test_a_refused_token_on_a_secret_exits_4_naming_it(self) -> None:
        self.env[TOKEN_ENV] = "wrong"
        code, _, err = self.forge("set-secret", "DEPLOY_KEY", stdin="v")
        self.assertEqual(code, 4)
        self.assertIn("GITEA_TOKEN", err)
        self.assertNotIn("wrong", err)

    def test_dispatch_posts_the_ref_and_inputs(self) -> None:
        code, out, err = self.forge("dispatch", "production.yml", "--input", "commit=abc", "--input", "note=a=b")
        self.assertEqual((code, out), (0, {}), err)
        self.assertEqual([(method, path, body) for method, path, body, _ in Gitea.seen],
                         [("POST", "/api/v1/repos/me/demo/actions/workflows/production.yml/dispatches",
                           {"ref": "main", "inputs": {"commit": "abc", "note": "a=b"}})])
        self.forge("dispatch", "production.yml", "--ref", "release")
        self.assertEqual(Gitea.seen[-1][2], {"ref": "release", "inputs": {}})

    def test_a_dispatch_the_gitea_refuses_ends_in_the_fix(self) -> None:
        Gitea.dispatched = 404
        code, _, err = self.forge("dispatch", "production.yml")
        self.assertEqual(code, 1)
        self.assertEqual(len(err.strip().splitlines()), 1)
        self.assertIn("workflow not found", err)
        self.assertTrue(err.strip().endswith("needs repository write"), err)

    def test_origin_is_read_as_typed_when_no_remote_is_given(self) -> None:
        for argv in (["init", "--quiet"], ["remote", "add", "origin", f"{self.base}/me/demo.git"],
                     ["config", "url.https://elsewhere.example/.insteadOf", f"{self.base}/"]):
            subprocess.run(["git", *argv], cwd=self.dir.name, capture_output=True, check=True)
        code, out, err = self.forge("describe", remote=None)
        self.assertEqual(code, 0, err)
        self.assertEqual(out["host"], "127.0.0.1")


if __name__ == "__main__":
    unittest.main()
