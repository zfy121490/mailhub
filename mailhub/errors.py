class MailHubError(Exception):
    """An error whose message is safe to show to the user and the AI client."""


class Offline(MailHubError):
    """The provider could not be reached; nothing was changed remotely."""


class AuthNeeded(MailHubError):
    """The user has to sign in again on this computer."""


class SendRejected(MailHubError):
    """The provider definitely did not accept the message."""


class SendUnknown(MailHubError):
    """The connection failed after the provider may have accepted the message."""
