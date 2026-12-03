import os

# These unit tests check the verified template answers and count Qwen calls, so the extra Qwen rewording
# step is off by default here. test_natural.py turns it on for its own tests.
os.environ.setdefault("UAIR_NATURAL", "0")
