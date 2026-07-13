# macOS signing stability report

Date: 2026-07-13
Worktree: `.worktrees/agent-browser-workspace`
Baseline: `8e2b85f2`

## Scope

- Kept changes limited to macOS packaging/signing stability.
- No Agent/Browser business logic changed.
- Added `mac.signIgnore` coverage only for explicit non-executable binary data:
  `.pyc`, Python `tzdata/zoneinfo`, Electron Framework `.pak`, and Tesseract vendor `.wasm` / `.traineddata(.gz)`.
- Extended `run-electron-builder.js` retry classification only for transient signing timestamp errors:
  `The timestamp service is not available` and `A timestamp was expected but was not found`.
- Other `codesign` failures remain fail-fast.

## RED

- `node --test tests/desktop-macos-signing-notarization.test.js`
  - Failed on missing ignore coverage for bundled Python `tzdata/zoneinfo`.
- `cd app && node --test scripts/run-electron-builder.test.js`
  - Failed on a fake `codesign --timestamp` result containing `The timestamp service is not available.`
  - Non-transient `codesign` fixture already stayed fail-fast.
- After the first real x64 attempt, process inspection showed `codesign --timestamp` still signing:
  `Electron Framework.framework/Versions/Current/Resources/.../locale.pak`.
  Added this real path to the config contract test; it failed before the `.pak` regex was corrected.

## GREEN

- `cd app && node --test scripts/run-electron-builder.test.js`
  - Pass: 3/3.
  - Covers GitHub 5xx retry, transient signing timestamp retry, and non-transient `codesign` fail-fast.
- `node --test tests/desktop-macos-signing-notarization.test.js`
  - Pass: 5/5.
  - Confirms data paths are ignored and native/app binaries are not ignored.
- `cd app && npm test`
  - Pass: 330/330.

## Real x64 build

- Final command:
  `cd app && node scripts/run-electron-builder.js --mac dmg:x64 zip:x64 --publish=never`
- Result: success, exit 0.
- Final build log only packaged `arch=x64`.
- Generated artifacts:
  - `app/dist/crawshrimp-v2.1.0-mac-x64.dmg`
  - `app/dist/crawshrimp-v2.1.0-mac-x64.zip`
  - matching `.blockmap` files
- No real transient timestamp failure occurred during the final build, so the automatic retry path was validated by the fake-builder test rather than by a live Apple timestamp outage.

## Signing verification

- `codesign --verify --deep --strict --verbose=2 app/dist/mac/抓虾.app`
  - Pass: valid on disk; satisfies its Designated Requirement.
- `codesign -dv --verbose=4 app/dist/mac/抓虾.app`
  - `Identifier=com.crawshrimp.app`
  - `Authority=Developer ID Application: yicheng xing (62AR7GLNK3)`
  - `TeamIdentifier=62AR7GLNK3`
  - `Runtime Version=26.4.0`

## Notes

- A plain `--mac --x64` invocation with this `build.yml` also expands the configured target arch list. To keep the real validation x64-only, the final run used electron-builder target suffix syntax: `--mac dmg:x64 zip:x64`.
- Before that was identified, one earlier real invocation did start arm64 after finishing x64. It was not used as the final validation evidence.
