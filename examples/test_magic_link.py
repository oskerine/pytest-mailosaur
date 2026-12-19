"""Magic-link example. Needs MAILOSAUR_API_KEY and MAILOSAUR_SERVER_ID."""

from pytest_mailosaur import MailosaurInbox


def test_magic_link(mailosaur_inbox: MailosaurInbox, mailosaur_email: str) -> None:
    mailosaur_inbox.create_message(
        mailosaur_email,
        subject="Your sign-in link",
        html=(
            '<a href="https://example.com/magic?token=abc">Sign in</a> '
            '<a href="https://example.com/help">Help</a>'
        ),
    )

    message = mailosaur_inbox.wait_for_email(sent_to=mailosaur_email)
    link = message.extract_link(contains="/magic", domain="example.com")
    assert link == "https://example.com/magic?token=abc"
