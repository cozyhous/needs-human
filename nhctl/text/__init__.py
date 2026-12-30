"""The fixed texts that nhctl writes into issues, in every language it knows.

- Writing: the setting `language` of the instance chooses the set (config.texts()).
- Reading: nhctl reads the phrases of every language, whatever the setting says. An owner may write in another language
  than the instance, and an issue may be older than the setting.
- Everything else that nhctl shows (output, errors, help) is always in English. OUTPUT is for the values that stand in both.

{names} in a text are filled with str.format. The words that are read back must differ between the languages, or mean the
same: tests/test_text.py checks that.
"""

from . import en, ko
from .texts import Texts

DEFAULT = "en"
LANGUAGES: dict[str, Texts] = {"en": en.TEXTS, "ko": ko.TEXTS}
OUTPUT = LANGUAGES["en"]
