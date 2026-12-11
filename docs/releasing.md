# Releasing

LumTracker uses [Semantic Versioning](https://semver.org/). Releases are cut by
pushing a `vX.Y.Z` git tag; GitHub Actions does the rest
(`.github/workflows/release.yml`).

## Cutting a release

1. Make sure `main` is green in CI.
2. Bump `version` in `backend/pyproject.toml` to the new `X.Y.Z`.
3. In `CHANGELOG.md`, move the entries under `[Unreleased]` into a new
   `## [X.Y.Z] - YYYY-MM-DD` section and update the compare links.
4. Commit and merge to `main` (via PR), e.g. `Release vX.Y.Z`.
5. Tag the merge commit and push the tag:

   ```sh
   git checkout main && git pull
   git tag -a vX.Y.Z -m "vX.Y.Z"
   git push origin vX.Y.Z
   ```

6. Watch the **Release** workflow. It will:
   - verify the tag matches `backend/pyproject.toml`
     (`.github/scripts/check_version.sh`); a mismatch fails the run;
   - build and push the multi-arch image to GHCR;
   - create a GitHub Release with auto-generated notes, grouped by PR label
     (see `.github/release.yml`). Tags with a suffix such as `v1.0.0-rc.1` are
     marked as pre-releases.

You can run the version check locally: `.github/scripts/check_version.sh vX.Y.Z`.

## Image tags

Images are published to `ghcr.io/jeroenlam/lumtracker` (repository name,
lowercased).

| Trigger            | Tags                                   |
| ------------------ | -------------------------------------- |
| Tag `vX.Y.Z`       | `X.Y.Z`, `X.Y`, `X`, `latest`          |
| Push to `main`     | `edge`, `sha-<short commit sha>`       |

Pre-release tags (e.g. `v1.0.0-rc.1`) do not move `latest`. Note that the
metadata action skips the `X` tag while the major version is `0`.

Images are built for `linux/amd64` and `linux/arm64` and include provenance
attestations and an SBOM.

## Pulling

```sh
docker pull ghcr.io/jeroenlam/lumtracker:latest   # newest release
docker pull ghcr.io/jeroenlam/lumtracker:1.2.3    # pinned release
docker pull ghcr.io/jeroenlam/lumtracker:edge     # latest main
```

If the package is private, log in first with a personal access token that has
`read:packages`: `echo $TOKEN | docker login ghcr.io -u <user> --password-stdin`.

## Pull request check

`.github/workflows/docker-build.yml` builds the image (amd64, no push) on PRs
touching `docker/`, `backend/` or `frontend/`, to catch Dockerfile breakage early.
