"""Shared HTTP behaviour for the Microsoft Graph and Gmail adapters."""
import httpx
from filelock import FileLock

from ..errors import AuthNeeded, MailHubError, Offline, SendRejected, SendUnknown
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
            raise Offline(f"{self.alias}：无法连接服务器（{type(e).__name__}）") from None
        except httpx.HTTPError as e:
            if sending:
                raise SendUnknown(f"提交后没有收到确认（{type(e).__name__}）") from None
            raise Offline(f"{self.alias}：连接中断（{type(e).__name__}）") from None
        if r.status_code < 400:
            return r
        if r.status_code == 404 and missing_ok:
            return None
        if r.status_code == 401:
            raise AuthNeeded(f"{self.alias} 的授权已失效。请用户在本机运行：mailhub login {self.alias}")
        try:
            err = r.json()["error"]
            reason = str(err.get("code") or err.get("status")) if isinstance(err, dict) else str(err)
        except Exception:
            reason = ""
        if sending:
            if r.status_code >= 500:
                raise SendUnknown(f"服务器返回 {r.status_code}，不能确定是否已发出")
            raise SendRejected(f"服务器拒绝发送（{r.status_code} {reason}）")
        if r.status_code >= 500 or r.status_code == 429:
            raise Offline(f"{self.alias}：服务器暂时不可用（{r.status_code}）")
        raise MailHubError(f"{self.alias}：请求失败（{r.status_code} {reason}）")

    def extra_headers(self):
        return {}
