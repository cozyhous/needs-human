"""The references that stand in the phrases of every language (nh_text_en.py, nh_text_ko.py).

Both language files have the same names. The watch scripts read the phrases of every language, whatever the setting `language` says, and
compare a sentence with the complete pattern of one language after the other. The words of two languages are never put into one pattern, because
that would accept sentences that nobody checked.

It runs with the Python of macOS, `/usr/bin/python3 -I` (3.9): standard library only, no syntax from 3.10 or later.
"""

# A pull request: #12, PR #12, owner/repository#12
PR = r"(?:PR\s*)?(?:[\w.-]+/[\w.-]+)?#\d+"
# An issue of the issue repository, as nh_registered_question.References marks it
REF = r"⟦\d+⟧"
