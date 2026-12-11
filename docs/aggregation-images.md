# Image cache (`lumtracker.aggregation.images`)

`ImageCache(root)` downloads remote covers once into `root` (the `/data` volume) and returns a
path relative to `root`, e.g. `ab/ab12...jpg` (sha256 of the URL; the first two hex characters
form the subdirectory; the extension comes from the sniffed content type). A second `fetch`
of the same URL is a pure filesystem hit; concurrent fetches of one URL share a single
download. Concurrency is bounded (`max_concurrency`, default 4).

## Security

Image URLs come from third-party metadata and are treated as hostile (SSRF):

- Only `http`/`https`; URLs with credentials are refused.
- The host is resolved and the fetch is refused if any address is loopback, private,
  link-local, multicast, reserved, unspecified or otherwise non-global (IPv4-mapped IPv6 is
  unwrapped first). Literal IPs are checked too. `allow_private_hosts=True` disables this
  (for local development/tests only).
- Redirects are followed manually (max 3) and every hop is re-validated.
- **DNS rebinding**: the connection is pinned to the validated IP (the URL host is replaced
  by the IP, `Host` header and TLS SNI/certificate verification keep the original name via
  httpx's `sni_hostname` extension), so there is no gap between validation and connection.
- Content is accepted only if its magic bytes are JPEG, PNG, GIF, WebP or AVIF, whatever the
  `Content-Type` says; SVG/HTML/empty bodies are refused.
- Size limit (`max_bytes`, default 10 MiB) is enforced while streaming; `Content-Length` is
  only an early rejection.
- Writes are atomic (temp file in the target directory, `os.replace`); temp files are removed
  on failure so partial files never appear.
- `path_for` resolves the path and raises `ValueError` for anything outside `root`
  (`..`, absolute paths, symlinks leaving the root); use it for any HTTP serving endpoint.

## Limits

- `ImageFetchError` messages never include response content; they are safe to log.
- Proxies/environment-configured HTTP proxies are not used by injected transports; if a
  deployment forces egress via a proxy, the pinned-IP connection goes through it as well.
- Cache entries never expire or get evicted; cleanup is out of scope.
