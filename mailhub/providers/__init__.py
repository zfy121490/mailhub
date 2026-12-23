"""One adapter per mail service. Every adapter exchanges raw MIME with the core.

save_draft(payload, old_id, thread) -> (remote_id, revision)   creates or replaces MailHub's own draft copy
draft_rev(remote_id)                -> current revision, or None when the copy is gone
send(payload, recipients, remote_id)-> {"provider_id", "sent_copy", "note"}; raises SendRejected or SendUnknown
find_sent(message_id, remote_id)    -> message ref in the sent folder, or None
search(query)                       -> (summaries, notes); each summary carries "thread", equal for mails of one conversation
folders()                           -> [{"name", "id"}]
organize(ids, action, folder)       -> None; action: read, unread, star, unstar, archive, trash, move
"""
from .. import store as _s


def make(store: "_s.Store", account: dict):
    kind = account["provider"]
    if kind == "demo":
        from .demo import Demo as P
    elif kind in ("jaist", "qq", "gmail-app", "imap"):
        from .imap_smtp import ImapSmtp as P
    elif kind == "outlook":
        from .graph import Graph as P
    elif kind == "outlook-app":
        from .outlook_app import OutlookApp as P
    elif kind == "gmail":
        from .gmail import Gmail as P
    else:
        raise ValueError(kind)
    return P(store, account)


class Provider:
    needs_remote_draft = False
    max_bytes = 20_000_000

    def __init__(self, store, account):
        self.store, self.account, self.alias = store, account, account["alias"]
        self.settings = account["settings"]
        self.max_bytes = self.settings.get("max_bytes", self.max_bytes)
