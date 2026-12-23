"""
Sending email. No provider has been chosen, so nothing is delivered.

For local development, MAIL_TO_CONSOLE=1 prints each message, address and live
codes included. It is off by default, so that neither ever reaches a server log.

Replace send_email to use a real one, and set DELIVERS to True: until then the
site does not say that alerts are live. A replacement should:
- give up on a send well within jobs.LEASE, or a second worker may send it too
- raise PermanentEmailError when trying again cannot help (a refused address);
  any other error is retried
- pass idempotency_key to the provider, if it has such a thing
"""

import logging
import os

DELIVERS = False

log = logging.getLogger("mailer")


class PermanentEmailError(Exception):
    pass


def send_email(to, subject, body, headers=None, idempotency_key=None):
    #the body carries live links and codes, so this is for development only
    if os.getenv("MAIL_TO_CONSOLE") != "1":
        log.warning("email not sent: there is no mail provider")
        return
    extra = "".join(f"{name}: {value}\n" for name, value in (headers or {}).items())
    print(f"--- email (not sent) ---\nTo: {to}\nSubject: {subject}\n{extra}\n{body}\n---",
          flush=True)
