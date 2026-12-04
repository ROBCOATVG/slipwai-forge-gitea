PATCH

**A Gitea that requires sign-in is recognised as a Gitea.** The keel finds this forge by asking a remote's
host `GET /api/v1/version` with no token, and only a 200 counted. A Gitea set to require sign-in answers that
with a 403, so it was never recognised: a project given such a remote had no forge recorded, nothing said so,
and its fleet built a slice before the first merge was refused with "no forge for <host>". A 403 on that path
now counts as well. A path Gitea does not have still answers 404, so the 403 is the API's own.

**Catch-up:** `slipwai forge install gitea` for this version. A project already made on such a host with no
forge recorded still needs `slipwai forge use gitea` once.
