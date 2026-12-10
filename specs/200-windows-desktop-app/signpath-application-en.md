# SignPath Foundation application — GRAF

Ready-to-submit answers for <https://signpath.org/apply>. The owner submits the
form; this file only fixes the answers and the evidence behind them.

## Project

- **Project name:** GRAF
- **Repository:** <https://github.com/yshishenya/graf>
- **Website / download page:** <https://rec.2brain.pro/download>
- **License:** GNU Affero General Public License v3.0 (`LICENSE` in the
  repository root), OSI-approved, no dual licensing.
- **Maintainer:** Yan Shishenya (<https://github.com/yshishenya>)
- **Code signing policy:** <https://rec.2brain.pro/download#code-signing-policy>
- **Privacy policy:** <https://rec.2brain.pro/privacy>

## What we want signed

- Windows x64 MSIX package (App Installer distribution) built by GitHub Actions
  from the public repository.
- Build inputs are pinned in the repository:
  - `apps/windows/Native/GrafAEC3/upstream.lock` — public mirror and commit for
    webrtc-audio-processing (AEC3);
  - `apps/windows/scripts/build-graf-ffmpeg.ps1` — pinned FFmpeg 7.1.5 archive
    and build steps;
  - `apps/windows/Directory.Packages.props` — NuGet package versions;
  - `apps/windows/Installer/GrafWindows.Package.wapproj` — packaging project,
    `Release|x64`.
- Build commands:

  ```powershell
  apps/windows/scripts/build-graf-aec3.ps1 -Configuration Release -Architecture x64 -SourceDirectory <aec3-src>
  apps/windows/scripts/build-graf-ffmpeg.ps1 -InstallDirectory <dir>
  msbuild apps/windows/Installer/GrafWindows.Package.wapproj /restore /m `
    /p:Configuration=Release /p:Platform=x64 `
    /p:GrafFFmpegRoot=<ffmpeg> /p:GrafAEC3Root=<aec3-src> /p:GrafAEC3BuildRoot=<aec3-build>
  ```

- Artifact: `GrafWindows.Package_<version>_x64.msix` from
  `apps/windows/Installer/out/`.
- CI: `.github/workflows/windows-pr.yml` is a test-only pull-request lane: it
  builds CMake test targets and runs `PublicAppInstallerTests`, but does not
  produce an MSIX. The MSIX itself is built by
  `.github/workflows/windows-tester-build.yml` (`msbuild` of the package
  project), which is a manual diagnostic build and not a pull-request gate.

## Open-source status

- Every source file and build script needed for the Windows package is in the
  public AGPL-3.0 repository. GRAF's own source contains no proprietary
  component, but the Windows package links and ships closed Microsoft
  runtime dependencies obtained through the public NuGet feed: WebView2,
  Windows App SDK (including its redistributable framework package
  dependency) and Microsoft VCLibs UWPDesktop. Their licenses are listed in
  `apps/windows/Installer/ThirdPartyNotices/`.
- Included third-party components keep their own licenses and are listed in
  `apps/windows/Installer/ThirdPartyNotices/` inside the package: FFmpeg
  (LGPL-2.1), webrtc-audio-processing/AEC3 (BSD), Abseil (Apache-2.0),
  WebView2, Windows App SDK, C++/WinRT.
- The server side of the product (meeting capture, transcripts, cabinet) is in
  the same public repository under the same license.

## Release status (honest answer)

GRAF is publicly released and actively maintained for macOS: signed with Apple
Developer ID, notarized by Apple, served from
<https://rec.2brain.pro/download>, with public releases at
<https://github.com/yshishenya/graf/releases>.

The Windows MSIX is complete and produced by CI from the same public
repository, but it has not been distributed publicly precisely because it
lacks a trusted code-signing certificate. We are applying so that this
already-built package can be released with a SignPath Foundation signature.
Test builds use a self-signed certificate and are not distributed.

## Team and roles

The project currently has a single maintainer, which is allowed by the policy
as long as roles are explicit:

- **Authors and reviewers:** repository owner `yshishenya`. Every change lands
  through a pull request with mandatory `governance-fast`, `macos-pr`,
  `pr-metadata` and Windows checks; direct pushes bypassing checks are not part
  of the process.
- **Approvers for signing:** repository owner `yshishenya`. Each signing
  request is approved manually.
- Multi-factor authentication is required for repository access; it will be
  enabled on the SignPath account before the first signing request.

## After approval

- Create the SignPath organization/project and signing policy, keep the slugs
  in CI secrets.
- Add a release-only signing step that submits the exact MSIX produced by the
  verified build; the test lane keeps using the self-signed certificate.
- Run `signtool verify /pa /all /tw` on the signed package and record the
  certificate `Subject`; that Subject becomes the approved `Publisher` in the
  manifest and `.appinstaller` (task T138).
- Publish only after the normal release gates: frozen candidate, one
  authoritative `release-full`, decision record, deploy dry-run, then the
  channel files.
