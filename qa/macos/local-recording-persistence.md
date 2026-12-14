# Local Recording Persistence Gate

This gate controls local recording artifacts after manual `Record`/`Stop`.
The current writer receives an app-owned microphone sample source and an
app-owned system-audio sample source explicitly.

## Required Evidence

- [ ] Recording starts only after current prerequisites pass.
- [ ] Stop finalizes meeting-transcription.wav, meeting-review.m4a and
  manifest.json.
- [ ] A missing, empty, partial or timeline-invalid required artifact is
  degraded or failed, never complete.
- [ ] The app exposes the local recording location after finalization.
- [ ] Current recordings use the GRAF application-support root.
- [ ] Recordings are read and written only under the GRAF application-support
  root of the current channel; the former `2brain Rec` directory is not read.
- [ ] Unknown historical manifest keys remain safely ignorable.
- [ ] No upload, transcription, dashboard publication, or external egress is
  triggered by local finalization.
- [ ] Historical v3/v4 packages remain readable only through the isolated
  queue compatibility path; a new writer never creates their files.

## Automated Validation

```sh
swift test --package-path apps/macos --filter 'LocalRecordingStoreTests|LocalRecordingManifestTests|LocalRecordingWriterTests|LocalRecordingWriterSystemAudioTests|SystemAudioRecordingPackageTests'
swift run --package-path apps/macos ContractValidation
sh apps/macos/Scripts/validate-local-recording-persistence.sh
```

## Manual Smoke

Use `tests/macos/browser-meetings/manual-recording-smoke.md` and verify the
three finalized package files directly. Historical smokes are useful context,
but the cleanup slice requires fresh evidence from the current build.
