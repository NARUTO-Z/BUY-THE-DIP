"""Deployment acceptance probe for anonymous Cloudflare Access protection."""

import argparse
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def request_status(url, method):
    request = Request(url, method=method)
    try:
        with build_opener(NoRedirect()).open(request, timeout=15) as response:
            return response.status, response.headers.get("Location", "")
    except HTTPError as error:
        return error.code, error.headers.get("Location", "")


def assert_anonymous_denied(origin, access_host, request=request_status):
    parsed = urlsplit(origin)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or parsed.path not in ("", "/") or parsed.query or parsed.fragment:
        raise ValueError("expected a private HTTPS origin")
    if not access_host.endswith(".cloudflareaccess.com"):
        raise ValueError("expected the Access team hostname")
    for method, path in (("GET", "/"), ("GET", "/market_snapshot.json"), ("POST", "/api/snapshot")):
        status, location = request(origin.rstrip("/") + path, method)
        redirect = urlsplit(location)
        challenge = (status in {302, 303, 307, 308} and redirect.scheme == "https"
                     and redirect.netloc == access_host and redirect.path.startswith("/cdn-cgi/access/"))
        if status not in {401, 403} and not challenge:
            raise ValueError(f"{method} {path} did not require Access (HTTP {status})")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("origin", help="Production or preview origin")
    parser.add_argument("access_host", help="Team hostname, with no scheme")
    args = parser.parse_args()
    assert_anonymous_denied(args.origin, args.access_host)
    print("Anonymous browser, snapshot and ingest requests were challenged or denied.")
