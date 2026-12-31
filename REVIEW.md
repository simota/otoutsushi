# REVIEW.md

## What Important means here
- A behaviour break, a saved song that no longer opens, audio or song data leaving the device
- A change under a path `.github/CODEOWNERS` lists below its first line, without the evidence for it in the pull request

## Do not report
- What `./scripts/verify.sh` checks: `noise`, `ruff`, `pytest`, `vitest`, `build`, `audit`, `rustfmt`, `cargo-test`, `xcodeproj`, `ios-core`, `e2e`
- `otoutsushi/vendor/`, `package-lock.json`, `src-tauri/Cargo.lock`, `src-tauri/icons/`, `ios/Otoutsushi.xcodeproj/`, `ios/OtoutsushiKit/Tests/OtoutsushiKitTests/Fixtures/`

## Always check
- Each rule under the Discipline heading of `AGENTS.md`
- `otoutsushi/text.py` and `ios/OtoutsushiKit/Sources/OtoutsushiKit/TextExport.swift` change together
- Each finding cites `file:line`
