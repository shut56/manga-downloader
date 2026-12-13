# Manga Downloader development guidelines

## Project priorities

Preserve the original application's functionality and public interfaces. Reliability,
correctness, data integrity, and upstream compatibility take priority over speed.
Prefer simple, maintainable solutions backed by a concrete technical need.

## Branches and Git permissions

- `master` is the stable branch of this fork. It contains accepted fixes and fork features.
- `upstream/master` refers to the original author's branch.
- Use `bugfix/*` for bug fixes and `feature/*` for new functionality. Develop changes on
  these branches and integrate them into `master` after review.
- Keep fixes intended for upstream independent of fork-specific changes. Exclude fork
  configuration, development instructions, and custom features from upstream pull requests.
- The immutable tag `v0.8.0` marks the original upstream baseline. Never move, overwrite,
  or delete an existing tag.
- Obtain explicit user permission before creating, deleting, or switching branches,
  committing, pushing, merging, rebasing, creating tags or releases, publishing changes,
  or performing destructive Git operations.
- Preserve user modifications. Never revert unrelated changes.

## Task workflow

For analysis-only tasks, leave project files unchanged. For implementation tasks:

1. Inspect the current branch, working tree, and relevant implementation.
2. Verify reported bugs. Distinguish confirmed defects from potential issues and preferences.
3. Identify the smallest change that addresses the root cause. Explain any necessary
   scope expansion and obtain approval before proceeding.
4. Implement only the requested changes. Avoid unrelated fixes, refactoring, formatting,
   speculative features, and future roadmap work.
5. Update the changelog for notable changes and add or update relevant tests.
6. Run validation and regression tests. Review the final diff for unintended changes.
7. Report the results and list newly discovered issues separately.

Obtain explicit user approval before changing the architecture, introducing breaking
changes, or editing this file.

## Upstream compatibility and fork features

- Minimize edits to upstream files. Preserve existing behavior unless a confirmed bug
  or an explicitly approved requirement calls for a change.
- Keep the original application independently functional. Prefer separate modules and,
  when needed, a separate entry point for fork features.
- Reuse upstream components. Prefer composition or inheritance over monkey patching.
- Modify upstream source for fork features only with explicit user approval and when
  no practical alternative exists.
- Defer GUI development until the download, cache, and archive mechanisms are stable.

## Data integrity

- Never silently delete downloaded images, archives, or cached data. Never invalidate
  the entire cache automatically.
- Preserve valid files and reuse valid cached images where appropriate. Preserve
  image quality unless conversion is explicitly required.
- Never silently create incomplete or corrupt archives. Prefer atomic writes and safe
  replacement. Protect existing valid results if an operation fails.
- Clean up temporary files created by the application.

## Network and security

- Keep credentials, cookies, tokens, and other sensitive information out of logs.
  Never send credentials to untrusted destinations.
- Respect rate limits and access restrictions. Prefer bounded retries and explicit timeouts.
- Validate external data before using it in filesystem operations.
- Never disable security mechanisms to work around application errors.

## Dependencies and file conventions

- Prefer the Python standard library. Avoid unnecessary dependencies and frameworks.
  Justify dependency changes and obtain explicit user approval before upgrading or
  replacing existing dependencies.
- Follow the existing code style and `.gitattributes`. Use UTF-8 and LF for new text
  files unless repository attributes specify otherwise. End text files with a newline.
- Preserve upstream line endings where consistent with repository attributes. Avoid
  unrelated whitespace changes. Obtain explicit approval for repository-wide normalization.

## Project structure

- Keep application code under `src/manga_downloader/`. Use absolute imports starting
  with `manga_downloader`, lightweight package initializers and no `sys.path` edits.
- `__main__.py` delegates to `main.main()` for the console UI and application loop.
  Shared exceptions and image/archive helpers live in `exceptions.py` and `utils.py`.
- Put site loaders in `downloaders/`, queue handling and selection in `batch/`,
  and browser authorization, lifetime and recovery in `browser/`. Keep Windows
  Job Objects in `browser/windows_jobs.py` and console integration in `platforms/`.
  Guard Windows API calls so imports remain safe on other platforms.
- Place new modules with their owning feature and regression tests in `tests/`.
  Keep user data relative to the working directory. Resolve retry files beside
  the input TXT and keep the source checkout and frozen EXE fallbacks separate.
- Do not create standalone documentation files for individual bug fixes, temporary
  investigation reports, implementation summaries, or manual validation plans unless
  explicitly requested by the user. Include such information in the final implementation
  report instead.

## Testing

- Use `python -m pip install -e .` in a development environment, then run
  `python -m unittest discover` from the repository root. The Windows build tests
  the same package directly from `src/` without an editable install.

- Add isolated regression tests for confirmed bugs whenever practical. Prefer `unittest`,
  temporary directories, and mocked network requests. Keep test doubles local to the tests.
- Never use real user data, credentials, or downloaded manga in automated tests.
- Run relevant tests after modifying code and the full existing suite whenever possible.
  Never change tests solely to hide a regression.

## Versioning and builds

- Follow [Semantic Versioning 2.0.0](https://semver.org/spec/v2.0.0.html).
  `VERSION` is the sole source of the application version. Change it only at the
  user's explicit direction. Package metadata reads `VERSION` dynamically in
  `pyproject.toml`. Keep dependency pins in the requirements files.
- Builds and GitHub Actions must leave tracked files (including `VERSION` and
  `CHANGELOG.md`), commits, branches, and existing tags unchanged. Only the release
  publishing job may create a new tag. All other jobs use read-only permissions.
- `build-windows.yml` handles branch pushes and manual builds. Both Windows workflows
  run tests and build the executable through `build.ps1`.
- Local Windows builds publish `dist/Manga_downloader-{VERSION}-{yyyyMMddHHmmss}.exe`.
  Capture local time once at build start. Publish atomically and fail if the name
  already exists. Never overwrite a local build or add a collision suffix.
- With `GITHUB_ACTIONS=true`, both CI and release builds use
  `dist/Manga_downloader-{VERSION}.exe`. Keep `FileVersion` and `ProductVersion`
  equal to `VERSION` in all builds.

## Stable Windows releases

- Prepare a stable `MAJOR.MINOR.PATCH` in `VERSION` and one dated section with
  release notes in `CHANGELOG.md` on `master`. Never increment the version automatically.
- Obtain explicit user approval for tag creation and publication before dispatching
  **Release Windows EXE** (`release-windows.yml`) from GitHub Actions on `master`.
  This single manual run takes no inputs and performs both operations. Tag pushes
  do not trigger releases. Serialize all runs in the same concurrency group.
- Reject any ref except `refs/heads/master`. Record the SHA checked out from the
  latest `origin/master`, derive `vMAJOR.MINOR.PATCH` from `VERSION`, and check for
  an existing tag or release before building. Fail on API errors. Validate the
  notes and retain them with the tested EXE and SHA-256 checksum as a run artifact.
- Only `publish` may use `contents: write`. Verify the artifact and repeat the
  checks with the built-in `GITHUB_TOKEN`, including drafts. Create a new annotated
  tag at the exact built SHA and publish the stable release with both assets and notes.
- On failure, report the exact error and inspect the remote tag, release and drafts.
  Follow the run summary for manual recovery using the saved artifact only after
  verifying the tag's commit. Never replace tags, releases or assets.

## Changelog

- Maintain `CHANGELOG.md` in English using [Keep a Changelog 0.3.0](https://keepachangelog.com/en/0.3.0/).
- Codex automatically records notable implemented changes under `Unreleased` without
  waiting for a separate request. Keep this section first.
- Describe changes from the user's perspective. Do not copy commit history or list
  planned work.
- Use only applicable categories from Added, Changed, Deprecated, Removed, Fixed,
  and Security. Omit empty categories.
- Preserve release history in reverse chronological order. Use ISO 8601 dates
  (`YYYY-MM-DD`) and maintain reference links to Git tags and version comparisons.

## Reporting

- Report in Russian. Keep reports concise and factual. Identify affected files and
  functions, relevant commands, test results, and any checks that could not run.
- Distinguish verified facts from assumptions. State unresolved issues, limitations,
  and potential regressions. Never invent results or repeat the full audit unless requested.
- For completed implementation tasks with file changes, end the report with a
  ready-to-use Git commit command scoped to the intended files. Use a concise English
  Conventional Commits message describing the changes. Omit the command for analysis-only
  tasks and tasks with no file changes.
