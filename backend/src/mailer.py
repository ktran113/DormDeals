"""
Sending email. No provider has been chosen, so nothing is delivered.

Replace send_email to use a real one.
"""


def send_email(to, subject, body):
    #the body carries a live verification token, so this is for development only
    print(f"--- email (not sent) ---\nTo: {to}\nSubject: {subject}\n\n{body}\n---", flush=True)
