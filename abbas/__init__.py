"""عباس: مساعد صوتي عربي للويندوز.

The package is deliberately split so the interesting parts (parsing, wake-word
matching, safety rules, action planning) are plain Python that can be tested
without a microphone, a speaker or Windows.
"""

__version__ = "1.2.0"
__all__ = ["__version__"]
