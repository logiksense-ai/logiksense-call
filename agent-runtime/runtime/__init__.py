"""The platform's own voice agent worker.

Runs conversations on LiveKit: speech-to-text, the language model and
text-to-speech, each through a chain of interchangeable providers with
automatic failover. Everything about *what* to say comes from the control
plane (``backend/``) over a signed API; this package only knows *how* to hold
a phone conversation well.
"""
