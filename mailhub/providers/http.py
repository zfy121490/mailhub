"""Shared HTTP behaviour for the Microsoft Graph and Gmail adapters."""
import httpx
from filelock import FileLock

from ..errors import AuthNeeded, MailHubError, Offline, SendRejected, SendUnknown
from ..i18n import tr
from . import Provider


class HttpProvider(Provider):
    needs_remote_draft = True
    base = ""
    transport = None  # tests replace this

    def token(self) -> str:
        raise NotImplementedError

    def _locked_token(self):
        with FileLock(self.store.base / "locks" / f"token-{self.alias}.lock", timeout=40):
            return self.token()

    def call(self, method, url, sending=False, missing_ok=False, auth=True, **kw):
        headers = {**self.extra_headers(), **kw.pop("headers", {})}
        if auth:
            headers["Authorization"] = "Bearer " + self._locked_token()
        full = url if url.startswith("https://") else self.base + url
        try:
            with httpx.Client(timeout=httpx.Timeout(60, connect=15), transport=self.transport) as c:
                r = c.request(method, full, headers=headers, **kw)
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout) as e:
            raise Offline(tr("{0}：无法连接服务器（{1}）", self.alias, type(e).__name__)) from None
        except httpx.HTTPError as e:
            if sending:
                raise SendUnknown(tr("提交后没有收到确认（{0}）", type(e).__name__)) from None
            raise Offline(tr("{0}：连接中断（{1}）", self.alias, type(e).__name__)) from None
        if r.status_code < 400:
            return r
        if r.status_code == 404 and missing_ok:
            return None
        if r.status_code == 401:
            raise AuthNeeded(tr("{0} 的授权已失效。请用户在本机运行：mailhub login {1}", self.alias, self.alias))
        try:
            err = r.json()["error"]
            reason = str(err.get("code") or err.get("status")) if isinstance(err, dict) else str(err)
        except Exception:
            reason = ""
        if sending:
            if r.status_code >= 500:
                raise SendUnknown(tr("服务器返回 {0}，不能确定是否已发出", r.status_code))
            raise SendRejected(tr("服务器拒绝发送（{0} {1}）", r.status_code, reason))
        if r.status_code >= 500 or r.status_code == 429:
            raise Offline(tr("{0}：服务器暂时不可用（{1}）", self.alias, r.status_code))
        raise MailHubError(tr("{0}：请求失败（{1} {2}）", self.alias, r.status_code, reason))

    def extra_headers(self):
        return {}
