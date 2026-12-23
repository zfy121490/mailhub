"""Delete saved credentials and the local MailHub data folder. Mail in the mailboxes is not touched."""
import shutil

from mailhub import secrets
from mailhub.store import Store

s = Store()
for a in s.all("SELECT alias FROM accounts"):
    for k in ("password", "msal", "google"):
        secrets.delete(f"{a['alias']}/{k}")
shutil.rmtree(s.base)
print("已删除：", s.base)
