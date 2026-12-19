"""Sign-up OTP example. Needs MAILOSAUR_API_KEY and MAILOSAUR_SERVER_ID.

Your application must send the email; here a test message is created in the inbox instead,
so the example can run without an application under test.
"""

from pytest_mailosaur import MailosaurInbox


def test_signup_otp(mailosaur_inbox: MailosaurInbox, mailosaur_email: str) -> None:
    # In a real test, your app sends this email when the user signs up with mailosaur_email.
    mailosaur_inbox.create_message(
        mailosaur_email,
        subject="Your verification code",
        html="<p>Your verification code is <b>482913</b></p>",
    )

    message = mailosaur_inbox.wait_for_email(
        sent_to=mailosaur_email, subject_contains="verification"
    )
    assert message.extract_code() == "482913"
