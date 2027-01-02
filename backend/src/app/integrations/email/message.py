"""Provider-independent email message (no imports of adapters, so no import cycle)."""

from dataclasses import dataclass
from email import policy
from email.message import EmailMessage as MimeMessage
from email.utils import formataddr

from app.core.config import Settings
from app.core.email_address import strip_line_breaks


@dataclass(frozen=True, repr=False)
class EmailMessage:
    to: str
    subject: str
    text_body: str
    html_body: str
    # Message-ID ổn định theo dòng outbox để đối soát khi SMTP có thể nhận trùng.
    message_id: str | None = None

    def __repr__(self) -> str:
        # Body/recipient may hold tokens, OTP codes or personal data: never print them.
        return f"EmailMessage(message_id={self.message_id!r})"


def build_mime(message: EmailMessage, recipient: str, settings: Settings) -> MimeMessage:
    mime = MimeMessage(policy=policy.SMTP)
    mime["From"] = formataddr((settings.mail_from_name, settings.mail_from_address))
    mime["To"] = recipient
    mime["Subject"] = strip_line_breaks(message.subject)
    if message.message_id:
        mime["Message-ID"] = strip_line_breaks(message.message_id)
    mime.set_content(message.text_body, charset="utf-8")
    if message.html_body:
        mime.add_alternative(message.html_body, subtype="html", charset="utf-8")
    return mime
