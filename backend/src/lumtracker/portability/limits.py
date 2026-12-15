"""Hard limits applied to every import (read at call time so tests can lower them)."""

#: Largest accepted upload (the compressed size for ``.gz`` files).
MAX_UPLOAD_BYTES = 20 * 1024 * 1024
#: Largest accepted document after decompression (guards against gzip bombs).
MAX_DECOMPRESSED_BYTES = 100 * 1024 * 1024
#: Largest number of list entries in one import.
MAX_ENTRIES = 20_000
#: Largest accepted JSON request body (username imports).
MAX_JSON_BODY_BYTES = 64 * 1024

#: BoardGameGeek import: most `/plays` pages read (100 plays each; BGG is limited to 1 request/s).
BGG_MAX_PLAY_PAGES = 50
#: BoardGameGeek import: most plays kept from one user.
BGG_MAX_PLAYS = 5_000
#: BoardGameGeek import: most collection items kept.
BGG_MAX_COLLECTION = 5_000
#: BoardGameGeek import: most games whose details are fetched when "fetch details" is on.
BGG_MAX_DETAIL_FETCHES = 300

#: Book CSV imports: most books searched at the providers in one import (ISBN, then title).
BOOK_MAX_LOOKUPS = 1_000
