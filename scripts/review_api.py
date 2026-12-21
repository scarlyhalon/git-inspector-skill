"""Optional HTTPS metadata adapter. No implicit credentials or redirects."""
import json
import os
import re
from urllib.parse import quote, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def fetch(url, headers):
    with build_opener(NoRedirect).open(Request(url, headers=headers), timeout=15) as response:
        return json.load(response)


def review(opt):
    github = opt.provider == "github"
    default = "https://api.github.com" if github else "https://gitlab.com/api/v4"
    base = (opt.api_base or default).rstrip("/")
    parts = urlsplit(base)
    if (parts.scheme != "https" or not parts.hostname or parts.username is not None
            or parts.query or parts.fragment or "\\" in base):
        raise ValueError("Use a trusted HTTPS API base without credentials or query")
    names = opt.project.split("/")
    if (len(names) < 2 or (github and len(names) != 2)
            or any(not re.fullmatch(r"[\w.-]+", p) or p in (".", "..") for p in names)):
        raise ValueError("Use owner/repository or group/subgroup/project")
    headers = {"Accept": "application/json"}
    if opt.token_env:
        token = os.environ.get(opt.token_env)
        if not token:
            raise ValueError("Specified token variable is empty")
        if github:
            headers["Authorization"] = "Bearer " + token
        else:
            headers["PRIVATE-TOKEN"] = token
    project = quote(opt.project, safe="/" if github else "")
    url = (f"{base}/repos/{project}/pulls/{opt.number}" if github else
           f"{base}/projects/{project}/merge_requests/{opt.number}")
    item = fetch(url, headers)

    def pages(endpoint):
        page = 1
        while True:
            values = fetch(f"{url}/{endpoint}?per_page=100&page={page}", headers)
            if not isinstance(values, list):
                raise ValueError("Expected API list")
            yield from values
            if len(values) < 100:
                break
            page += 1

    if github:
        reviewers = {p["login"] for p in item.get("requested_reviewers", [])}
        reviewers.update(r["user"]["login"] for r in pages("reviews") if r.get("user"))
    else:
        reviewers = {p["username"] for p in item.get("reviewers", [])}
    ids = [c["sha" if github else "id"] for c in pages("commits")]
    count = item.get("commits", len(ids)) if github else len(ids)
    end = opt.offset + opt.limit
    return dict(provider=opt.provider, project=opt.project, number=opt.number,
                title=item["title"], state="merged" if item.get("merged") else item["state"],
                reviewers=sorted(reviewers), total=count, items=ids[opt.offset:end],
                more=len(ids) > end, truncated=count > len(ids))
