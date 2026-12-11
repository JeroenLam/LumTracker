"""Hard limits applied to every import (read at call time so tests can lower them)."""

#: Largest accepted upload (the compressed size for ``.gz`` files).
MAX_UPLOAD_BYTES = 20 * 1024 * 1024
#: Largest accepted document after decompression (guards against gzip bombs).
MAX_DECOMPRESSED_BYTES = 100 * 1024 * 1024
#: Largest number of list entries in one import.
MAX_ENTRIES = 20_000
#: Largest accepted JSON request body (username imports).
MAX_JSON_BODY_BYTES = 64 * 1024
