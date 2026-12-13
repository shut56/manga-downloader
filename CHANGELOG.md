# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/0.3.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- Download manga sequentially from a TXT list of URLs and retry failed or unfinished titles using a separate file.
- Select chapters before a batch starts. Titles and volumes expand independently and show selected and total chapter counts. Select all chapters from a collapsed title or press Space on any volume header to select or clear its chapters without changing its expansion state. Collapsing a title preserves selections and remembers which volumes were open. Batch archives include only selected chapters, and skipped titles stay out of retry files.

### Changed

- Direct links and TXT lists now share the same chapter picker, download and retry workflow. A single title opens with its volumes collapsed. Failed or cancelled direct downloads save a retry list in the working directory.
- Moved the Python application to a `src` layout. After an editable install, run it with `python -m manga_downloader`.
- Local Windows builds now include the build start date and time in the executable filename to preserve earlier builds. GitHub Actions filenames remain unchanged.

### Fixed

- Windows console confirmations now recognize the physical Y and N keys regardless of the active keyboard layout.
- Batch selection now uses `[+]` and `[-]` for collapsed and expanded titles so both indicators display in the classic Windows console.
- Temporarily disable QuickEdit in the Windows console to prevent accidental mouse selection from pausing downloads.
- On Windows, ChromeDriver and its browser processes are now tied to the downloader's lifetime. If Chrome fails to start and a verified orphaned session is cleared, the download retries once with the same chapter selection.
- Fixed HTTP 403 errors on Seimanga in batch downloads by preserving the chapter Referer without its query parameters. Both modes now restrict cookies and tokens to their intended destinations.
- Relative TXT queue paths now fall back to the application folder when the file is missing from the working directory. Missing files and invalid UTF-8 now have distinct error messages.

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

[Unreleased]: https://github.com/shut56/manga-downloader/compare/d2c4d27452e5647a86199744039882d14bed7799...HEAD
[0.9.0]: https://github.com/shut56/manga-downloader/compare/v0.8.1...d2c4d27452e5647a86199744039882d14bed7799
[0.8.1]: https://github.com/shut56/manga-downloader/compare/v0.8.0...v0.8.1
[0.8.0]: https://github.com/shut56/manga-downloader/tree/v0.8.0
