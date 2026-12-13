# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/0.3.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.10.0] - 2026-12-14

### Added

- Download manga sequentially from a UTF-8 TXT list. The queue skips duplicate URLs, reports invalid lines and shows progress for each title.
- Select titles, volumes or individual chapters in one interactive menu. Expand groups independently, see selected and total chapter counts, and press Space on a volume header to select or clear its chapters. Collapsing a title preserves selections and remembers which volumes were open.
- Retry failed, interrupted or pending downloads from a separate TXT file. The file preserves the original order, excludes titles skipped by choice and never overwrites an existing retry list.

### Changed

- Direct links and TXT lists now share the same selection, download and retry workflow. A single title opens with its volumes collapsed. Retry files are saved in the working directory for direct links and beside the input file for TXT lists.
- PDF and CBZ archives include only the selected chapters. Unselected volumes are left untouched. A detected page download failure prevents archive generation for that title.
- MangaLib and HentaiLib each prompt for a token once per queue. Sites that use Chrome continue to use the existing browser profile.
- Moved the Python application to a `src` layout. After an editable install, run it with `python -m manga_downloader`.
- Local Windows builds now include the build start date and time in the executable filename to preserve earlier builds. GitHub Actions filenames remain unchanged.

### Fixed

- HTTP 401 and 403 responses during image downloads on Chrome-based sites now trigger the existing cookie refresh or sign-in flow. Persistent failures reach the retry limit and are reported as failed downloads.
- Image requests to CDNs such as those used by Seimanga retain the chapter Referer without exposing its query parameters.
- Relative TXT paths are checked in the working directory first, then beside the executable or in the source checkout root. Missing files and invalid UTF-8 now have distinct error messages.
- Windows console confirmations now recognize the physical Y and N keys regardless of the active keyboard layout.
- The chapter picker uses ASCII indicators `[+]` and `[-]` for compatibility with the classic Windows console. QuickEdit is temporarily disabled to prevent accidental text selection from pausing downloads.
- On Windows, Job Objects tie ChromeDriver and its browser processes to the downloader's lifetime. If Chrome fails to start and a verified orphaned session is cleared, the downloader retries once with the same chapter selection.

### Security

- Image requests and redirects restrict cookies and authorization tokens to their intended destinations. Queue input rejects URLs containing credentials or recognized authentication parameters.

## [0.9.0] - 2026-12-13

### Added

- The **Images only** option saves selected chapters in their original image formats and quality without creating or changing PDF or CBZ files.
- Regression tests cover all three output formats and verify that Images only preserves existing archives.

### Changed

- Maintainers can publish a stable Windows release in one manual GitHub Actions run from `master`. The workflow creates an annotated tag on the tested commit and publishes the standalone executable and its SHA-256 checksum.
- The release workflow checks for existing tags and releases, including drafts, and verifies the checksum before publication. It retains the tested files and release notes for recovery if publication fails.

## [0.8.1] - 2026-12-13

### Added

- A PowerShell script to build a standalone Windows executable with PyInstaller.
- Automated Windows builds and downloadable build artifacts in GitHub Actions.
- The application version in the executable filename and Windows file properties.
- Regression tests for archive generation.

### Fixed

- CBZ and PDF archives can be rebuilt when the manga folder already contains archives or other files.
- Archive generation skips files in volume folders, subdirectories in chapter folders, and unrelated files such as `desktop.ini` and `Thumbs.db`.
- Chapters and pages are sorted numerically, including fractional chapter numbers. Equal numbers are ordered by name.
- Chapters without a valid numeric name and images without a page number are skipped with a warning.
- Volumes with no matching pages no longer produce empty CBZ files or trigger PDF conversion.

## [0.8.0] - 2026-12-13

### Added

- The original Manga Downloader console application as the baseline for this fork.

[Unreleased]: https://github.com/shut56/manga-downloader/compare/v0.10.0...HEAD
[0.10.0]: https://github.com/shut56/manga-downloader/compare/d2c4d27452e5647a86199744039882d14bed7799...v0.10.0
[0.9.0]: https://github.com/shut56/manga-downloader/compare/v0.8.1...d2c4d27452e5647a86199744039882d14bed7799
[0.8.1]: https://github.com/shut56/manga-downloader/compare/v0.8.0...v0.8.1
[0.8.0]: https://github.com/shut56/manga-downloader/tree/v0.8.0
