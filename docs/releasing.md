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

## Release notes

Each release has a file in `docs/release-notes/X.Y.Z.md` with the highlights, the upgrade notes and the
known limits. The workflow does not read it: it creates the GitHub Release with `--generate-notes`. After
the release exists, the maintainer replaces the body with the file:

```sh
gh release edit vX.Y.Z --notes-file docs/release-notes/X.Y.Z.md
```

## Release 0.3.0 checklist

1. On `main`, the CI run for the release commit is green, and `backend/pyproject.toml`,
   `backend/uv.lock` and `backend/src/lumtracker/__init__.py` all say `0.3.0`.
2. Check the version against the tag name: `bash .github/scripts/check_version.sh v0.3.0`.
3. `CHANGELOG.md` has a `## [0.3.0] - 2026-12-16` section and `docs/release-notes/0.3.0.md` exists.
4. Merge the release commit to `main`.
5. The maintainer tags that merge commit and pushes the tag. This environment cannot push tags, so
   run these commands yourself, replacing `<commit>` with the full SHA of the merge commit on `main`:

   ```sh
   git fetch origin && git tag -a v0.3.0 -m "LumTracker v0.3.0" <commit> && git push origin v0.3.0
   ```

6. The tag starts the **Release** workflow. It runs the CI jobs first, then:
   - checks that the tag matches `backend/pyproject.toml` (`check_version.sh`);
   - builds the multi-arch (`linux/amd64`, `linux/arm64`) image and pushes it to
     `ghcr.io/jeroenlam/lumtracker` with the tags `0.3.0`, `0.3` and `latest` (no `0` tag, because the
     major version is 0, and no `latest` for pre-releases);
   - creates the GitHub Release `v0.3.0` with generated notes.
7. Replace the Release body with the notes, using the command in the section above, and check the
   image pull: `docker pull ghcr.io/jeroenlam/lumtracker:0.3.0`.

## Dry run

To check the release pipeline without publishing anything, run the **Release** workflow
manually (Actions tab, *Run workflow*, or
`gh workflow run release.yml --ref <branch>`). It runs the full CI, then builds the
multi-arch (amd64 + arm64) image but does not log in to GHCR or push. Only pushes of
`main` and `v*.*.*` tags publish.

> The `edge` image is published from a branch literally named `main`. If your default
> branch has another name, either rename it or change `branches` in `release.yml`.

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

## Continuous integration

`.github/workflows/ci.yml` runs on every pull request and on pushes to any branch except
Dependabot's (those are covered by their pull request), so the default branch is checked
whatever it is called:

| Job | What it checks |
|---|---|
| **Backend** (Python 3.13) | ruff lint and format, strict mypy, pytest with a 90% coverage floor, and that the built wheel ships the Alembic migrations |
| **Frontend** | lint, typecheck, test and build. Skipped automatically until `frontend/package.json` exists |
| **Docker image smoke test** | builds the image and runs `docker/test-image.sh`: health, non-root user, data persistence across restarts, read-only root filesystem |
| **CI passed** | a single aggregate check. Require this one in branch protection |

`release.yml` calls the same workflow first (`needs: ci`), so an image is never published
from a commit whose checks fail. Run the equivalent locally with `make check`, and
`docker/test-image.sh` for the image.

Dependabot (`.github/dependabot.yml`) opens weekly grouped updates for GitHub Actions,
the backend's `uv` dependencies, the Dockerfile and, later, the frontend's npm packages.

### Recommended repository settings

* Branch protection on `main`: require the **CI passed** check and a pull request.
* Settings -> Actions -> General: workflow permissions can stay read-only; the release job
  requests `packages: write` itself.
