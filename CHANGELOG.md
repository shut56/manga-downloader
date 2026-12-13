# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/0.3.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.8.1] - 2026-12-13

### Added

- Reproducible Windows executable builds using PyInstaller.
- Automated builds through GitHub Actions.
- Application versioning and Windows executable version metadata.
- Regression tests for archive generation.

### Fixed

- Archive generation failing when existing CBZ or PDF files are present.
- Archive generation failing due to unrelated files and directories.
- Inconsistent sorting of chapters and pages.
- Handling of unsupported chapter and page names.
- Creation of empty archives when no valid pages are available.

## [0.8.0] - 2026-12-13

### Added

- Initial upstream baseline of Manga Downloader.

[Unreleased]: https://github.com/shut56/manga-downloader/compare/v0.8.1...HEAD
[0.8.1]: https://github.com/shut56/manga-downloader/compare/v0.8.0...v0.8.1
[0.8.0]: https://github.com/shut56/manga-downloader/tree/v0.8.0