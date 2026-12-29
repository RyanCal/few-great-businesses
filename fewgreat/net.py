"""Polite downloads: one place that sets the client name, the speed limit and the retries."""
import gzip
import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request


class Gone(Exception):
    """The address answered 404: the thing is not there."""


class Offline(Exception):
    """Every try failed. The caller keeps its work and tries again later."""


class _SameHost(urllib.request.HTTPRedirectHandler):
    """Keys go to the host they are for. A redirect to another host is not followed."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urllib.parse.urlsplit(newurl).netloc != urllib.parse.urlsplit(req.full_url).netloc:
            return None
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class Net:
    def __init__(self, user_agent, per_second=4, tries=4, timeout=40, sleep=time.sleep, opener=None, contact=""):
        self.user_agent = user_agent
        self.contact = contact          # for the SEC, which asks for it, and for nobody else
        self.gap = 1.0 / per_second
        self.tries = tries
        self.timeout = timeout
        self._sleep = sleep
        self._open = opener or urllib.request.build_opener(_SameHost).open
        self._lock = threading.Lock()
        self._last = {}
        self._closed = {}      # host -> until when not to ask it again

    def agent_for(self, host):
        return f"{self.user_agent} {self.contact}" if self.contact and (host == "sec.gov" or host.endswith(".sec.gov")) else self.user_agent

    def _wait(self, host):
        with self._lock:
            now = time.monotonic()
            at = max(now, self._last.get(host, 0) + self.gap)
            self._last[host] = at
        if at > now:
            self._sleep(at - now)

    def get(self, url, headers=None, max_bytes=80_000_000):
        host = url.split("/")[2]
        why = ""
        for n in range(self.tries):
            if time.monotonic() < self._closed.get(host, 0):
                raise Offline(f"{host}: turned this program away, not asked again for ten minutes")
            self._wait(host)
            req = urllib.request.Request(
                url, headers={"User-Agent": self.agent_for(host), "Accept-Encoding": "gzip", **(headers or {})})
            try:
                with self._open(req, timeout=self.timeout) as r:
                    body = r.read(max_bytes + 1)
                    if len(body) > max_bytes:
                        raise Offline(f"{host}: answer larger than {max_bytes} bytes")
                    if r.headers.get("Content-Encoding") == "gzip":
                        body = gzip.decompress(body)
                    return body
            except urllib.error.HTTPError as e:
                if e.code in (404, 410):
                    raise Gone(url) from None
                why = f"HTTP {e.code}"
                if e.code in (403, 429):       # it says no: stop asking, don't knock harder
                    self._closed[host] = time.monotonic() + 600
                    raise Offline(f"{host}: HTTP {e.code}, it turned this program away. The SEC does that above 10 requests "
                                  "a second, or when `contact` doesn't say who is asking") from None
                if e.code in (400, 401, 405):
                    break
            except Offline:
                raise
            except Exception as e:  # name lookup, timeouts, broken answers: all worth another try
                why = type(e).__name__
            self._sleep(2 * (n + 1) ** 2)
        raise Offline(f"{host}: {why}")

    def download(self, url, path, most=6_000_000_000):
        """A large file, straight to disk. Cut off in the middle, the next try goes on where this one stopped."""
        host, part, tag = url.split("/")[2], path.with_name(path.name + ".part"), path.with_name(path.name + ".part.tag")
        why = ""
        for n in range(self.tries):
            have = part.stat().st_size if part.exists() and tag.exists() else 0
            head = {"User-Agent": self.agent_for(host)}
            if have:                     # only if it is still the same file, else from the start
                head |= {"Range": f"bytes={have}-", "If-Range": tag.read_text()}
            self._wait(host)
            try:
                with self._open(urllib.request.Request(url, headers=head), timeout=self.timeout) as r:
                    going_on = getattr(r, "status", 200) == 206
                    tag.write_text(r.headers.get("ETag") or r.headers.get("Last-Modified") or "")
                    left = r.headers.get("Content-Length")
                    size = (have if going_on else 0) + int(left) if left else None
                    with open(part, "ab" if going_on else "wb") as f:
                        while chunk := r.read(1 << 20):
                            f.write(chunk)
                            if f.tell() > most:
                                raise Offline(f"{host}: the file is larger than {most} bytes")
                if size is None or part.stat().st_size == size:
                    part.replace(path)
                    tag.unlink(missing_ok=True)
                    return path
                why = "cut off"
            except urllib.error.HTTPError as e:
                if e.code in (404, 410):
                    raise Gone(url) from None
                why = f"HTTP {e.code}"
                if e.code in (400, 401, 403, 405, 429):
                    break
                if e.code == 416:
                    part.unlink(missing_ok=True)
            except Offline:
                raise
            except Exception as e:
                why = type(e).__name__
            self._sleep(2 * (n + 1) ** 2)
        raise Offline(f"{host}: {why}")

    def json(self, url, headers=None):
        body = self.get(url, headers)
        try:
            return json.loads(body)
        except ValueError:
            raise Offline(f"{url.split('/')[2]}: answer is not JSON") from None
