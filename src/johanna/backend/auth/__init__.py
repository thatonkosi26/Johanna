"""Backend authentication and role-based authorisation.

* ``passwords`` -- password policy and scrypt hashing (standard library).
* ``service`` -- sign-in, sessions, first-run setup, account administration, audit.
* ``permissions`` -- the server-side route permission matrix (fails closed).
* ``gate`` -- the WSGI middleware that enforces all of the above on every request.

Account records live in ``johanna.persistence.accounts``.
"""
