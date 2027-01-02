# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).
Breaking changes are called out with a **BREAKING** marker and scheduled according to the policy in `COMPATIBILITY.md`.

## [1.72.4](https://github.com/stranske/Workflows/compare/v1.72.3...v1.72.4) (2027-01-02)


### Bug Fixes

* **guarded-merge:** refuse a head without a successful Gate verdict ([#6998](https://github.com/stranske/Workflows/issues/6998)) ([#7025](https://github.com/stranske/Workflows/issues/7025)) ([90a4b0b](https://github.com/stranske/Workflows/commit/90a4b0beba5507da71276a86e07a38377f4a07f1))

## [1.72.3](https://github.com/stranske/Workflows/compare/v1.72.2...v1.72.3) (2027-01-02)


### Bug Fixes

* pin verifier corpus dispatch to the preflight host ([#7077](https://github.com/stranske/Workflows/issues/7077)) ([149791e](https://github.com/stranske/Workflows/commit/149791ec8404523d09c817ed79467ba910ca4d92))

## [1.72.2](https://github.com/stranske/Workflows/compare/v1.72.1...v1.72.2) (2027-01-02)


### Bug Fixes

* restore verifier Gate upload detection ([#7074](https://github.com/stranske/Workflows/issues/7074)) ([9d754c4](https://github.com/stranske/Workflows/commit/9d754c445e38be5078187c4943821300a0a5159c))

## [1.72.1](https://github.com/stranske/Workflows/compare/v1.72.0...v1.72.1) (2027-01-02)


### Bug Fixes

* **contracts:** enforce sign and entity type on snapshot facts ([#6986](https://github.com/stranske/Workflows/issues/6986)) ([bb14a58](https://github.com/stranske/Workflows/commit/bb14a58d255fd400cc1a7d0bd9dd4f8445e33663))

## [1.72.0](https://github.com/stranske/Workflows/compare/v1.71.6...v1.72.0) (2027-01-02)


### Features

* **verifier:** bind Gate deliberate-break proof for post-merge review ([#6880](https://github.com/stranske/Workflows/issues/6880)) ([b0b3758](https://github.com/stranske/Workflows/commit/b0b375824795bd96e2200aa214fefb4e67d8886c))


### Bug Fixes

* **keepalive:** protect nested acceptance criteria and concurrent PR body edits ([#7049](https://github.com/stranske/Workflows/issues/7049)) ([#7053](https://github.com/stranske/Workflows/issues/7053)) ([a34a3b2](https://github.com/stranske/Workflows/commit/a34a3b2c4866ff100a6f2f3608abceea6fdc734a))
* **pr-meta:** keep held and copied issue text from closing issues ([#7055](https://github.com/stranske/Workflows/issues/7055)) ([2c28363](https://github.com/stranske/Workflows/commit/2c28363df77ea4feda912d9cbc86c9d40649498a))

## [1.71.6](https://github.com/stranske/Workflows/compare/v1.71.5...v1.71.6) (2027-01-02)


### Bug Fixes

* **health-85:** stop one large backlog starving the other repos ([#6921](https://github.com/stranske/Workflows/issues/6921)) ([#7039](https://github.com/stranske/Workflows/issues/7039)) ([5bb511b](https://github.com/stranske/Workflows/commit/5bb511b17a51868bd0b20fc0d05c18d66e10322c))

## [1.71.5](https://github.com/stranske/Workflows/compare/v1.71.4...v1.71.5) (2027-01-02)


### Bug Fixes

* **consumer-sync:** judge campaign runs by printed output after the merge ([#7044](https://github.com/stranske/Workflows/issues/7044)) ([f89fb78](https://github.com/stranske/Workflows/commit/f89fb78cec5721746397339e03a3159e9365c97c)), refs [#7042](https://github.com/stranske/Workflows/issues/7042)

## [1.71.4](https://github.com/stranske/Workflows/compare/v1.71.3...v1.71.4) (2027-01-02)


### Bug Fixes

* **check_deliberate_break:** accept proofs when only some parametrized cases skip ([#7029](https://github.com/stranske/Workflows/issues/7029)) ([859edc6](https://github.com/stranske/Workflows/commit/859edc637f3b0a2eb02a471003703ee69f947408))
* **check_deliberate_break:** select text-mutation sources from candidate paths ([#7035](https://github.com/stranske/Workflows/issues/7035)) ([61b955c](https://github.com/stranske/Workflows/commit/61b955c64755f1f56d37529eb801fba7a62ec19a))
* **gate-pending:** make the merge hold real for Renovate and stop covering a running Gate ([#7027](https://github.com/stranske/Workflows/issues/7027)) ([7965032](https://github.com/stranske/Workflows/commit/7965032521b4d98b42073356b8abfd984e4f9cc4))
* prevent CI budget backfill starvation and pin job attempts ([#7038](https://github.com/stranske/Workflows/issues/7038)) ([654d8a6](https://github.com/stranske/Workflows/commit/654d8a67c14e59c5bb68e344b8fb781412dfe898))

## [1.71.3](https://github.com/stranske/Workflows/compare/v1.71.2...v1.71.3) (2027-01-02)


### Bug Fixes

* finish stranske/Workflows[#6958](https://github.com/stranske/Workflows/issues/6958) (closer repair) ([#7028](https://github.com/stranske/Workflows/issues/7028)) ([6aa54aa](https://github.com/stranske/Workflows/commit/6aa54aaa1b0313aadce6ab15526afbce11d25ede))

## [1.71.2](https://github.com/stranske/Workflows/compare/v1.71.1...v1.71.2) (2027-01-01)


### Bug Fixes

* **check_deliberate_break:** parse full pytest node ids in fallback markers ([#6196](https://github.com/stranske/Workflows/issues/6196)) ([d4529eb](https://github.com/stranske/Workflows/commit/d4529eb8bdc90fa8e6bc56c3cc04c6076407f5e0))
* finish stranske/Workflows[#6896](https://github.com/stranske/Workflows/issues/6896) (closer repair) ([#7016](https://github.com/stranske/Workflows/issues/7016)) ([514c774](https://github.com/stranske/Workflows/commit/514c7748dbce7fcdb8b9089623a9c5e7afe9f229))
* **keepalive:** prefer explicit acceptance commands ([#6999](https://github.com/stranske/Workflows/issues/6999)) ([20f6d89](https://github.com/stranske/Workflows/commit/20f6d89ed2671c25846ec4aed344b10cfd29eaca))
* **runners:** preserve resolved merges when PR branches advance ([#7013](https://github.com/stranske/Workflows/issues/7013)) ([afdc28e](https://github.com/stranske/Workflows/commit/afdc28ed0863825852b4db6b5671962af71759f3))

## [1.71.1](https://github.com/stranske/Workflows/compare/v1.71.0...v1.71.1) (2027-01-01)


### Bug Fixes

* **autofix:** recognize Gate summary job variants ([#6966](https://github.com/stranske/Workflows/issues/6966)) ([#6989](https://github.com/stranske/Workflows/issues/6989)) ([aa24d26](https://github.com/stranske/Workflows/commit/aa24d2626f1bb76dad853e2b415c50dec710e7b9))
* **gate-pending:** deliver the placeholder to every receiver again ([#6997](https://github.com/stranske/Workflows/issues/6997)) ([9a131c7](https://github.com/stranske/Workflows/commit/9a131c7129452baf80154153cf0d1897ca420a44))
* **maint-82:** file source findings on the timer, where a held plan cannot stop it ([#6982](https://github.com/stranske/Workflows/issues/6982)) ([b244536](https://github.com/stranske/Workflows/commit/b244536e024d412ff1913c9b6cb30a889cb8ce5f))
* **retry:** honor Retry-After for secondary throttling ([#6988](https://github.com/stranske/Workflows/issues/6988)) ([8d48c26](https://github.com/stranske/Workflows/commit/8d48c265b2e06098d5140b2d1b42b0011546e95c))
* **verifier:** count unlabelled runs, ignore older Gate proof, limit cited lookups ([#6968](https://github.com/stranske/Workflows/issues/6968)) ([10dead2](https://github.com/stranske/Workflows/commit/10dead2d898982a43bd093e808a9f4a16259e7a9))

## [1.71.0](https://github.com/stranske/Workflows/compare/v1.70.27...v1.71.0) (2027-01-01)


### Features

* **maint-71:** file findings on source files instead of blocking deliveries ([#6961](https://github.com/stranske/Workflows/issues/6961)) ([8ecf2c4](https://github.com/stranske/Workflows/commit/8ecf2c4d29c151233137566fd5bbc51b7fb9e002))


### Bug Fixes

* **gate-pending:** run the placeholder only where the verdict is published again ([#6963](https://github.com/stranske/Workflows/issues/6963)) ([22b1f12](https://github.com/stranske/Workflows/commit/22b1f12246ed0cdb7045147c3b7a5f311ca08187))

## [1.70.27](https://github.com/stranske/Workflows/compare/v1.70.26...v1.70.27) (2027-01-01)


### Bug Fixes

* **maint-68:** scope sync-failure alarm excerpt to named failed step ([#6896](https://github.com/stranske/Workflows/issues/6896)) ([#6908](https://github.com/stranske/Workflows/issues/6908)) ([6e4f79d](https://github.com/stranske/Workflows/commit/6e4f79d3d5d7b4ca16cdc0769332aef0ebef4224))

## [1.70.26](https://github.com/stranske/Workflows/compare/v1.70.25...v1.70.26) (2027-01-01)


### Bug Fixes

* **gate-pending:** wait in the queue of the workflow that publishes the verdict ([#6952](https://github.com/stranske/Workflows/issues/6952)) ([832fde2](https://github.com/stranske/Workflows/commit/832fde20e7881db1049e079ade4f00ab9583ffe4))
* **scripts:** fix the review findings that block the template deliveries ([#6930](https://github.com/stranske/Workflows/issues/6930)) ([48462cc](https://github.com/stranske/Workflows/commit/48462ccb895379bc76af2692ccf7af3ccff4e431))


### Performance Improvements

* **verifier:** ask each evidence classifier once per question ([#6949](https://github.com/stranske/Workflows/issues/6949)) ([2ed0edf](https://github.com/stranske/Workflows/commit/2ed0edf8c767ed23a292238edd271d96b0c987b9))

## [1.70.25](https://github.com/stranske/Workflows/compare/v1.70.24...v1.70.25) (2027-01-01)


### Bug Fixes

* **verifier:** format a delivered script for 3.14 consumers and check them all ([#6948](https://github.com/stranske/Workflows/issues/6948)) ([8819a02](https://github.com/stranske/Workflows/commit/8819a027b73db77bec556c148eef2937931d4f92))

## [1.70.24](https://github.com/stranske/Workflows/compare/v1.70.23...v1.70.24) (2027-01-01)


### Bug Fixes

* **contracts:** check date-times without the optional package ([#6926](https://github.com/stranske/Workflows/issues/6926)) ([dc87728](https://github.com/stranske/Workflows/commit/dc8772849717965203fbaea007150d1ffcae4d75))

## [1.70.23](https://github.com/stranske/Workflows/compare/v1.70.22...v1.70.23) (2026-12-31)


### Bug Fixes

* **weekly-metrics:** adversarial follow-up for [#6575](https://github.com/stranske/Workflows/issues/6575) window pagination ([#6894](https://github.com/stranske/Workflows/issues/6894)) ([#6904](https://github.com/stranske/Workflows/issues/6904)) ([7e1439b](https://github.com/stranske/Workflows/commit/7e1439b444b3c3a08f2d6feaa4c3188e07b90841))

## [1.70.22](https://github.com/stranske/Workflows/compare/v1.70.21...v1.70.22) (2026-12-31)


### Bug Fixes

* **gate:** heal deliberate-break CI regressions ([#6871](https://github.com/stranske/Workflows/issues/6871)) ([#6889](https://github.com/stranske/Workflows/issues/6889)) ([b393350](https://github.com/stranske/Workflows/commit/b39335088bd52584abe5eb4fc623680c88a21d1a))

## [1.70.21](https://github.com/stranske/Workflows/compare/v1.70.20...v1.70.21) (2026-12-31)


### Bug Fixes

* **sync:** align resolve_mypy_pin with trip-planner ([#6878](https://github.com/stranske/Workflows/issues/6878)) ([#6886](https://github.com/stranske/Workflows/issues/6886)) ([d8b77b2](https://github.com/stranske/Workflows/commit/d8b77b2933251510610f2364159caaee9561d457))

## [1.70.20](https://github.com/stranske/Workflows/compare/v1.70.19...v1.70.20) (2026-12-31)


### Bug Fixes

* **sync:** replace the removed guard variant instead of keeping it ([#6887](https://github.com/stranske/Workflows/issues/6887)) ([347eca9](https://github.com/stranske/Workflows/commit/347eca9ff2ffe52a864fd89acc4ad7d8b602dfb4))

## [1.70.19](https://github.com/stranske/Workflows/compare/v1.70.18...v1.70.19) (2026-12-31)


### Bug Fixes

* **sync:** let the delivered files pass at every receiver ([#6865](https://github.com/stranske/Workflows/issues/6865)) ([eaa2cab](https://github.com/stranske/Workflows/commit/eaa2cab79eabee2df8e0cb31fd47ab923b29dfd2))

## [1.70.18](https://github.com/stranske/Workflows/compare/v1.70.17...v1.70.18) (2026-12-31)


### Bug Fixes

* **maint-68:** persist failed upstream issue upserts across summary runs ([#6846](https://github.com/stranske/Workflows/issues/6846)) ([#6853](https://github.com/stranske/Workflows/issues/6853)) ([467459a](https://github.com/stranske/Workflows/commit/467459a54179d4a3ad42622caf9475973e22a35d))
* **resolve_mypy_pin:** drop obsolete SIM108 per-file ignore ([#6857](https://github.com/stranske/Workflows/issues/6857)) ([#6860](https://github.com/stranske/Workflows/issues/6860)) ([2d7a4af](https://github.com/stranske/Workflows/commit/2d7a4af5afee2e51c1fb5a9b75fea68dc7f891ee))

## [1.70.17](https://github.com/stranske/Workflows/compare/v1.70.16...v1.70.17) (2026-12-31)


### Bug Fixes

* **#6836:** Counter_Risk[#1309](https://github.com/stranske/Workflows/issues/1309) clearance requires post-regeneration sync-core round ([#6843](https://github.com/stranske/Workflows/issues/6843)) ([f354a72](https://github.com/stranske/Workflows/commit/f354a72f8c82102de7e180788e048625c1bcd839))
* finish stranske/Workflows[#6831](https://github.com/stranske/Workflows/issues/6831) (closer repair) ([#6851](https://github.com/stranske/Workflows/issues/6851)) ([913aa9b](https://github.com/stranske/Workflows/commit/913aa9b417f7c19b97d2ba9a6b6d274a8a2b8f33))
* **health-68:** require completion marker for dead-schedule good runs ([#6841](https://github.com/stranske/Workflows/issues/6841)) ([528fa6c](https://github.com/stranske/Workflows/commit/528fa6c715c17721d17aa29b5ad9b3186fdea2c8))
* **ledger_validate:** align stderr loop with trip-planner upstream ([#6858](https://github.com/stranske/Workflows/issues/6858)) ([1b51395](https://github.com/stranske/Workflows/commit/1b51395dffc3c0a6235a18e55eece9010a838e69))
* **pr-meta:** defer Closes [#6318](https://github.com/stranske/Workflows/issues/6318) until runner workflow A3/A4 complete ([#6850](https://github.com/stranske/Workflows/issues/6850)) ([130f640](https://github.com/stranske/Workflows/commit/130f6402ffcbcd6ab60cdc9e362930fb3f2f8672))
* **sync:** align discover_model_catalog with trip-planner 6d32002 ([#6791](https://github.com/stranske/Workflows/issues/6791)) ([#6838](https://github.com/stranske/Workflows/issues/6838)) ([b9d7dbc](https://github.com/stranske/Workflows/commit/b9d7dbca84807b8fdf1763e3baf3957206cb40fb))
* **user-review-report:** verify github-actions[bot] publisher identity for markers ([#6849](https://github.com/stranske/Workflows/issues/6849)) ([06f8976](https://github.com/stranske/Workflows/commit/06f8976ca5a0135439edca2e5b655308f5b901cf))

## [1.70.16](https://github.com/stranske/Workflows/compare/v1.70.15...v1.70.16) (2026-12-31)


### Bug Fixes

* **contracts:** reject impossible tracked-variable calendar dates ([#6797](https://github.com/stranske/Workflows/issues/6797)) ([0e18ef4](https://github.com/stranske/Workflows/commit/0e18ef440387c9a37619a86b862df2292bb05e6e)), refs [#6769](https://github.com/stranske/Workflows/issues/6769)
* **gate-blocker:** verify PR head before deleting blocker comment ([#6781](https://github.com/stranske/Workflows/issues/6781)) ([f84fe65](https://github.com/stranske/Workflows/commit/f84fe65ac1e6cf7de0c8d852e23a1f7b6b4e298d))
* **health-71:** Health 68 drift failures are not dead schedules ([#6800](https://github.com/stranske/Workflows/issues/6800)) ([#6823](https://github.com/stranske/Workflows/issues/6823)) ([4d9a1c5](https://github.com/stranske/Workflows/commit/4d9a1c5d3e6e515617f9016351daa5d70d2d8907))
* **health-85:** finish scheduled runs when backfill halts mid-fleet ([#6822](https://github.com/stranske/Workflows/issues/6822)) ([06b8104](https://github.com/stranske/Workflows/commit/06b8104b70d13473228d314ca239462d79adaf21))
* **langchain:** align verdict_extract output write with trip-planner ([#6809](https://github.com/stranske/Workflows/issues/6809)) ([ec1f731](https://github.com/stranske/Workflows/commit/ec1f731448394582fb01d5b06bea7bc15ed1beaf))
* **ledger_validate:** drop unused noqa suppressions for maint-68 sync ([#6812](https://github.com/stranske/Workflows/issues/6812)) ([58d6a1f](https://github.com/stranske/Workflows/commit/58d6a1f5678ad7f7a825dcccacbab0bcd957ab42))
* **maint52:** reject co-resolves as task-2 pair log evidence ([#6811](https://github.com/stranske/Workflows/issues/6811)) ([#6824](https://github.com/stranske/Workflows/issues/6824)) ([843173c](https://github.com/stranske/Workflows/commit/843173c7e1fff4401c079d768ef0b30cf854ac16))
* **sync:** align check_docs_drift removeprefix with trip-planner ([#6785](https://github.com/stranske/Workflows/issues/6785)) ([#6813](https://github.com/stranske/Workflows/issues/6813)) ([4b3fb5c](https://github.com/stranske/Workflows/commit/4b3fb5c36072083791447aa8747b7962aa8bfe5d))
* **sync:** align decode_raw_input BOM strip with trip-planner ([#6805](https://github.com/stranske/Workflows/issues/6805)) ([e5bb200](https://github.com/stranske/Workflows/commit/e5bb2004024fb54442a7f3b50225c99dccda2624))
* **sync:** align NativeCapacityUnavailable declaration with trip-planner ([#6820](https://github.com/stranske/Workflows/issues/6820)) ([c729791](https://github.com/stranske/Workflows/commit/c729791568446101fe75fe672fb17717f08d94f6))
* **sync:** drop stale ARG002 noqa on EmbeddingProvider.supports_model ([#6818](https://github.com/stranske/Workflows/issues/6818)) ([2282715](https://github.com/stranske/Workflows/commit/2282715d4e405b335d0c9484dc0d67988465c4e7))
* **sync:** reconcile discover_model_catalog noqa with trip-planner ([#6817](https://github.com/stranske/Workflows/issues/6817)) ([d091e84](https://github.com/stranske/Workflows/commit/d091e849a885c0fabc846520cb56b80ce1339c32))
* **tools:** drop redundant abstractmethod pass stubs in LLMProvider ([#6819](https://github.com/stranske/Workflows/issues/6819)) ([bd51c8d](https://github.com/stranske/Workflows/commit/bd51c8dfcee2abef53bf0635f512509a2f4b5ec5))

## [1.70.15](https://github.com/stranske/Workflows/compare/v1.70.14...v1.70.15) (2026-12-31)


### Bug Fixes

* **autofix:** stop when the head changes during the formatter wait ([#6782](https://github.com/stranske/Workflows/issues/6782)) ([e096db6](https://github.com/stranske/Workflows/commit/e096db69468cd823e01b179f4eccf36cc303389e)), refs [#6778](https://github.com/stranske/Workflows/issues/6778)

## [1.70.14](https://github.com/stranske/Workflows/compare/v1.70.13...v1.70.14) (2026-12-31)


### Bug Fixes

* **sync:** deliver root model_selection_policy.json with exact template sync ([#6773](https://github.com/stranske/Workflows/issues/6773)) ([da73df7](https://github.com/stranske/Workflows/commit/da73df7612b38c4a750a9358af8bd760d7fd0538))

## [1.70.13](https://github.com/stranske/Workflows/compare/v1.70.12...v1.70.13) (2026-12-31)


### Bug Fixes

* **health-86:** route Maint 52 failure alerts to pytest regression targets ([#6772](https://github.com/stranske/Workflows/issues/6772)) ([e4f11f5](https://github.com/stranske/Workflows/commit/e4f11f509cd1999ce4d9284b694d281b3e16bd1d))

## [1.70.12](https://github.com/stranske/Workflows/compare/v1.70.11...v1.70.12) (2026-12-31)


### Bug Fixes

* **gate:** migrate [#6719](https://github.com/stranske/Workflows/issues/6719) acceptance out of issue-numbered script ([#6729](https://github.com/stranske/Workflows/issues/6729)) ([#6733](https://github.com/stranske/Workflows/issues/6733)) ([dff8361](https://github.com/stranske/Workflows/commit/dff83611d069b8104d1c0a9c0c24eeab50e7c1dd))

## [1.70.11](https://github.com/stranske/Workflows/compare/v1.70.10...v1.70.11) (2026-12-31)


### Bug Fixes

* **contracts:** reject null as_reported_value when value is numeric ([#6761](https://github.com/stranske/Workflows/issues/6761)) ([1c9c0e1](https://github.com/stranske/Workflows/commit/1c9c0e1122c818f1ddc904f0dad5ca883a27d986))
## [1.70.10](https://github.com/stranske/Workflows/compare/v1.70.9...v1.70.10) (2026-12-30)


### Bug Fixes

* finish stranske/Workflows[#6453](https://github.com/stranske/Workflows/issues/6453) (closer repair) ([#6748](https://github.com/stranske/Workflows/issues/6748)) ([ed733ab](https://github.com/stranske/Workflows/commit/ed733ab6a789482c8435d29e464f48ff48202dff))

## [1.70.9](https://github.com/stranske/Workflows/compare/v1.70.8...v1.70.9) (2026-12-30)


### Bug Fixes

* **codex-run:** preserve merge commits and merge-only edits during pre-push sync ([#6737](https://github.com/stranske/Workflows/issues/6737)) ([2d1f238](https://github.com/stranske/Workflows/commit/2d1f238d390a914aa49cd04e284e9bb796a6fa1d))

## [1.70.8](https://github.com/stranske/Workflows/compare/v1.70.7...v1.70.8) (2026-12-30)


### Bug Fixes

* **health-85:** enforce wall-clock backfill budget and checkpoint run_summaries ([#6738](https://github.com/stranske/Workflows/issues/6738)) ([#6742](https://github.com/stranske/Workflows/issues/6742)) ([ef75d84](https://github.com/stranske/Workflows/commit/ef75d8485ba03d94072f59bfebffc6b3c16439a5))
* **keepalive:** upstream autoReconcileTasks exact-match and acceptance guards ([#6740](https://github.com/stranske/Workflows/issues/6740)) ([4044ef8](https://github.com/stranske/Workflows/commit/4044ef86f2b9a3cf6558605fc4e831e76af87023))
* **sync:** end program-file product-edit conflicts only after upstream carry ([#6453](https://github.com/stranske/Workflows/issues/6453)) ([#6581](https://github.com/stranske/Workflows/issues/6581)) ([6fb2998](https://github.com/stranske/Workflows/commit/6fb299828e8697e760c1393f3a7f8b0444e57311))

## [1.70.7](https://github.com/stranske/Workflows/compare/v1.70.6...v1.70.7) (2026-12-30)


### Bug Fixes

* **deliberate-break:** prefer non-test implementation path in fallback inference ([#6676](https://github.com/stranske/Workflows/issues/6676)) ([de97e1c](https://github.com/stranske/Workflows/commit/de97e1c0816629229972315e4d4cf80aa373bd00))
* **gate:** run unreadable-workflow check from default-branch scripts ([#6589](https://github.com/stranske/Workflows/issues/6589)) ([#6632](https://github.com/stranske/Workflows/issues/6632)) ([adf11ba](https://github.com/stranske/Workflows/commit/adf11bad48c0b7d6931402dc25af65aecea489c5))

## [1.70.6](https://github.com/stranske/Workflows/compare/v1.70.5...v1.70.6) (2026-12-30)


### Bug Fixes

* finish stranske/Workflows[#6684](https://github.com/stranske/Workflows/issues/6684) (closer repair) ([#6700](https://github.com/stranske/Workflows/issues/6700)) ([d33096d](https://github.com/stranske/Workflows/commit/d33096da58bc837ff8f1a3d32311f2f9cb02391a))
* verifier corpus trial status and dispatch host edge cases ([#6694](https://github.com/stranske/Workflows/issues/6694)) ([#6732](https://github.com/stranske/Workflows/issues/6732)) ([24c44bc](https://github.com/stranske/Workflows/commit/24c44bc66ab082961ff6003691b2c8b623529ac6))

## [1.70.5](https://github.com/stranske/Workflows/compare/v1.70.4...v1.70.5) (2026-12-30)


### Bug Fixes

* **autofix:** yield to formatter on lint-only Gate failures ([#6596](https://github.com/stranske/Workflows/issues/6596)) ([7fdfab2](https://github.com/stranske/Workflows/commit/7fdfab2d3c6c6432989bd4a1aaa14d8d210e134c))
* finish stranske/Workflows[#6671](https://github.com/stranske/Workflows/issues/6671) (closer repair) ([#6706](https://github.com/stranske/Workflows/issues/6706)) ([bfb2a5d](https://github.com/stranske/Workflows/commit/bfb2a5d8b29ee94488204a0fd8ad1cff8aaa910d))
* **gate:** migrate [#6672](https://github.com/stranske/Workflows/issues/6672) acceptance out of issue-numbered script ([#6698](https://github.com/stranske/Workflows/issues/6698)) ([#6701](https://github.com/stranske/Workflows/issues/6701)) ([edfac6e](https://github.com/stranske/Workflows/commit/edfac6e18b2e1803c39f598155f25598ffb6c6fb))
* **model-pins:** read every model id in a declared fleet JSON file ([#6727](https://github.com/stranske/Workflows/issues/6727)) ([5ca34bc](https://github.com/stranske/Workflows/commit/5ca34bcf535c0eac715006016291f83cc50a62fa))

## [1.70.4](https://github.com/stranske/Workflows/compare/v1.70.3...v1.70.4) (2026-12-30)


### Bug Fixes

* **autofix:** fence autofix Run context when diagnostics extraction is empty ([#6720](https://github.com/stranske/Workflows/issues/6720)) ([8dbc168](https://github.com/stranske/Workflows/commit/8dbc16827524b6746b1e647ef8ff7ebf91d0520a))

## [1.70.3](https://github.com/stranske/Workflows/compare/v1.70.2...v1.70.3) (2026-12-30)


### Bug Fixes

* **health-46:** do not overwrite non-alert auth-expiring issues ([#6714](https://github.com/stranske/Workflows/issues/6714)) ([#6716](https://github.com/stranske/Workflows/issues/6716)) ([4e957c0](https://github.com/stranske/Workflows/commit/4e957c004c353e38ed7f7934199c9637b42b25d4))

## [1.70.2](https://github.com/stranske/Workflows/compare/v1.70.1...v1.70.2) (2026-12-30)


### Bug Fixes

* **autofix:** require independent confirmation before editing from CI log excerpts ([#6711](https://github.com/stranske/Workflows/issues/6711)) ([8bdce2d](https://github.com/stranske/Workflows/commit/8bdce2d862fd2cc32e15b1c06932dd53c788d29a))
* **health-85:** support &gt;1 MB reports, throttle checkpointing, and isolated replay test ([#6709](https://github.com/stranske/Workflows/issues/6709)) ([#6712](https://github.com/stranske/Workflows/issues/6712)) ([542ee0b](https://github.com/stranske/Workflows/commit/542ee0b7750f8f713f28ccfe576ddb0b79df4157))

## [1.70.1](https://github.com/stranske/Workflows/compare/v1.70.0...v1.70.1) (2026-12-30)


### Bug Fixes

* **health-68:** restore scheduled consumer drift compare ([#6695](https://github.com/stranske/Workflows/issues/6695)) ([#6699](https://github.com/stranske/Workflows/issues/6699)) ([0b0afad](https://github.com/stranske/Workflows/commit/0b0afad584fc501dd4cb891f9b1d09aa4a9f55d3))
* prioritize explicit review rejections ([#6689](https://github.com/stranske/Workflows/issues/6689)) ([faba53f](https://github.com/stranske/Workflows/commit/faba53f8a7767f386ad442c2cf096c91bae084fd))
* verify all profile production incumbent labels before corpus promotion ([#6705](https://github.com/stranske/Workflows/issues/6705)) ([a2a1a84](https://github.com/stranske/Workflows/commit/a2a1a84cf512757dd6a5f1d27f24ad6cb25684bf))

## [1.70.0](https://github.com/stranske/Workflows/compare/v1.69.0...v1.70.0) (2026-12-30)


### Features

* **autofix:** attach masked CI log excerpts to repair prompts ([#6476](https://github.com/stranske/Workflows/issues/6476)) ([#6593](https://github.com/stranske/Workflows/issues/6593)) ([5da4efa](https://github.com/stranske/Workflows/commit/5da4efa5f66a44be1c023294e3639bec6a321b71))
* **verifier:** extract stdlib evidence-channel grammar and omit uncited optional failures ([#6673](https://github.com/stranske/Workflows/issues/6673)) ([97dfb3e](https://github.com/stranske/Workflows/commit/97dfb3e85d660d55aba0ed4a1b66b7ab07eb5354))


### Bug Fixes

* finish stranske/Workflows[#6448](https://github.com/stranske/Workflows/issues/6448) (closer repair) ([#6630](https://github.com/stranske/Workflows/issues/6630)) ([473713c](https://github.com/stranske/Workflows/commit/473713c800595d885d06d5d18e1e78c6afe9af32))
* **gate:** close network-guard Black failure and shallow [#6614](https://github.com/stranske/Workflows/issues/6614) probes ([#6465](https://github.com/stranske/Workflows/issues/6465)) ([#6691](https://github.com/stranske/Workflows/issues/6691)) ([2f0bc2d](https://github.com/stranske/Workflows/commit/2f0bc2d491a9aab0293c3ad9ac4207247c14f961))
* **health-71:** include timed_out and timeout-cancelled runs in dead-schedule detection ([#6685](https://github.com/stranske/Workflows/issues/6685)) ([#6688](https://github.com/stranske/Workflows/issues/6688)) ([b07e08e](https://github.com/stranske/Workflows/commit/b07e08e0c250788715fcc8ad1e50cd322d86376f))
* **health-85:** durable Gate run summaries for CI time budget ([#6684](https://github.com/stranske/Workflows/issues/6684)) ([#6690](https://github.com/stranske/Workflows/issues/6690)) ([2af6a25](https://github.com/stranske/Workflows/commit/2af6a25bb5e46175f9f5efbdb1d82031a5639918))
* **health-86:** look up watched workflow by file path, not run title ([#6616](https://github.com/stranske/Workflows/issues/6616)) ([2cdf5b7](https://github.com/stranske/Workflows/commit/2cdf5b7155c246a84cb8464c875b51c5399d626f))
* **runners:** scope agent-run-base app_token and clear WORKFLOWS_TOKEN ([#6667](https://github.com/stranske/Workflows/issues/6667)) ([#6670](https://github.com/stranske/Workflows/issues/6670)) ([824a1eb](https://github.com/stranske/Workflows/commit/824a1ebbb30586b82cc2a9d7b4f742a150d2f03d))

## [1.69.0](https://github.com/stranske/Workflows/compare/v1.68.1...v1.69.0) (2026-12-30)


### Features

* **gate-blocker:** publish stuck-PR facts from Gate followups ([#6437](https://github.com/stranske/Workflows/issues/6437)) ([#6466](https://github.com/stranske/Workflows/issues/6466)) ([f94df23](https://github.com/stranske/Workflows/commit/f94df23f95b978299d63a918da84b36b5d739d44))


### Bug Fixes

* **autofix:** retry unproductive root-loop completions without a new commit ([#6618](https://github.com/stranske/Workflows/issues/6618)) ([82c93b3](https://github.com/stranske/Workflows/commit/82c93b3b99c5f60fe0cb41748dde09457759b5cb))
* classify late user-review fixes before wrong replies ([#6656](https://github.com/stranske/Workflows/issues/6656)) ([ed16866](https://github.com/stranske/Workflows/commit/ed16866ebfdedd81b9e8f1cc3f92f07f15fbeeb7))
* **cursor:** use push token when pre-push PR lookup hits rate limits ([#6475](https://github.com/stranske/Workflows/issues/6475)) ([#6592](https://github.com/stranske/Workflows/issues/6592)) ([4c8277a](https://github.com/stranske/Workflows/commit/4c8277af8a3b524cf132c003aa2ae60225c66eed))
* finish canary stuck-delivery incompleteness guards ([#6539](https://github.com/stranske/Workflows/issues/6539)) ([#6649](https://github.com/stranske/Workflows/issues/6649)) ([e72ccca](https://github.com/stranske/Workflows/commit/e72cccaad3a32e10446cd86482343b06b5593505))
* finish stranske/Workflows[#6426](https://github.com/stranske/Workflows/issues/6426) (closer repair) ([#6650](https://github.com/stranske/Workflows/issues/6650)) ([c4c2bae](https://github.com/stranske/Workflows/commit/c4c2bae53fcbbbbd1425cfe5305b54be5fa6fa60))
* **gate:** pass bounded NEEDS_RESULTS instead of toJSON(needs) ([#6639](https://github.com/stranske/Workflows/issues/6639)) ([#6644](https://github.com/stranske/Workflows/issues/6644)) ([24f4a63](https://github.com/stranske/Workflows/commit/24f4a639313fdef89055e7a69be5a7b41b4796ea))
* **health-71:** isolate unreadable tracker repos and report unread counts ([#6500](https://github.com/stranske/Workflows/issues/6500)) ([#6598](https://github.com/stranske/Workflows/issues/6598)) ([3cc7103](https://github.com/stranske/Workflows/commit/3cc7103ff3095a7971b46b0c8c85f07dde0f18da))
* **maint-68:** require verified open campaign PR for expected_plan_id and refresh_key cadence checks ([#6657](https://github.com/stranske/Workflows/issues/6657)) ([#6661](https://github.com/stranske/Workflows/issues/6661)) ([3319bd0](https://github.com/stranske/Workflows/commit/3319bd07703a208382097903b6ab1981e514e73c))
* **renovate:** give npm and cargo lock refreshes their own pull request ([#6654](https://github.com/stranske/Workflows/issues/6654)) ([859b669](https://github.com/stranske/Workflows/commit/859b6697bb5a783d3e275162c8e35b197ccafe0f))
* **retry:** classify HTTP 429 secondary rate limits ([#6641](https://github.com/stranske/Workflows/issues/6641)) ([#6648](https://github.com/stranske/Workflows/issues/6648)) ([3f51029](https://github.com/stranske/Workflows/commit/3f51029c22b9759cb96ab746ed473058030e5d61))
* **runners:** skip push when target PR is closed ([#6555](https://github.com/stranske/Workflows/issues/6555)) ([#6613](https://github.com/stranske/Workflows/issues/6613)) ([f505f15](https://github.com/stranske/Workflows/commit/f505f1537364e6f01d2ee3c8b8d952e2859ef59a))
* **runners:** stop dropping commits on failed fetch or agents/*.md edits ([#6619](https://github.com/stranske/Workflows/issues/6619)) ([ed8d131](https://github.com/stranske/Workflows/commit/ed8d1314563140f660ba0e5255076b97eb66c972))
* **verifier:** optional evidence gaps must not withhold verdicts ([#6419](https://github.com/stranske/Workflows/issues/6419)) ([#6472](https://github.com/stranske/Workflows/issues/6472)) ([e586e55](https://github.com/stranske/Workflows/commit/e586e55d029385bd0aad678dadc5972a107663da))

## [1.68.1](https://github.com/stranske/Workflows/compare/v1.68.0...v1.68.1) (2026-12-29)


### Bug Fixes

* **agents-guard:** preserve foreign blocking statuses on shared commit SHA ([#6588](https://github.com/stranske/Workflows/issues/6588)) ([#6631](https://github.com/stranske/Workflows/issues/6631)) ([5b380ac](https://github.com/stranske/Workflows/commit/5b380ac2b15415515809bbfea9376297017d2c83))
* **keepalive:** require full path match when task names a folder path ([#6567](https://github.com/stranske/Workflows/issues/6567)) ([0f721d6](https://github.com/stranske/Workflows/commit/0f721d6868b157a158360244b7878e3b6eff3d0b))
* **maint-82:** don't spend recovery retry while Gate is red ([#6627](https://github.com/stranske/Workflows/issues/6627)) ([7d5b2de](https://github.com/stranske/Workflows/commit/7d5b2de40dd52a5ea943e6411ccad37836cb3848))
* **product_user_session:** direct CLI ImportError with foreign scripts/ on PYTHONPATH ([#6633](https://github.com/stranske/Workflows/issues/6633)) ([#6634](https://github.com/stranske/Workflows/issues/6634)) ([424a35e](https://github.com/stranske/Workflows/commit/424a35e3bfac85125e1e60101ce07dd2d3de3ba2))
* **source-context:** honour negation before repository-qualified references ([#6636](https://github.com/stranske/Workflows/issues/6636)) ([#6638](https://github.com/stranske/Workflows/issues/6638)) ([c6f564c](https://github.com/stranske/Workflows/commit/c6f564c27e364939beab2b4969b4ec20ccc9957d))
* **sync:** record pre-sync Maint 68 failures as sync_failed ([#6428](https://github.com/stranske/Workflows/issues/6428)) ([#6487](https://github.com/stranske/Workflows/issues/6487)) ([58b8410](https://github.com/stranske/Workflows/commit/58b84108f0064759856b24654540b560278dc250))
* **tests:** drop the [#6614](https://github.com/stranske/Workflows/issues/6614) test that needs a commit missing from main ([#6646](https://github.com/stranske/Workflows/issues/6646)) ([0276319](https://github.com/stranske/Workflows/commit/0276319e327737534fea628d6e713c0e61e949f2))
* **verifier:** ignore release and automation PRs in open-sibling check ([#6626](https://github.com/stranske/Workflows/issues/6626)) ([#6629](https://github.com/stranske/Workflows/issues/6629)) ([b67da27](https://github.com/stranske/Workflows/commit/b67da2705c5f2c3cb50a58bd7ef4c3fe6dc1fa35))

## [1.68.0](https://github.com/stranske/Workflows/compare/v1.67.1...v1.68.0) (2026-12-29)


### Features

* deliver experiment tick-1798425814-stranske-workflows-6458 ([#6494](https://github.com/stranske/Workflows/issues/6494)) ([0d167f4](https://github.com/stranske/Workflows/commit/0d167f4de43b0181e8a1f79c7500c66ac2171a0c))
* **health-68:** report canary sync deliveries stuck past 24h ([#6539](https://github.com/stranske/Workflows/issues/6539)) ([#6611](https://github.com/stranske/Workflows/issues/6611)) ([e114198](https://github.com/stranske/Workflows/commit/e11419867d0e68f9c156071c9a03abaef94c8636))


### Bug Fixes

* **#6533:** correct agent:retry docs and stop test writing repo root ([#6608](https://github.com/stranske/Workflows/issues/6608)) ([d60dc4e](https://github.com/stranske/Workflows/commit/d60dc4e4163dd00ebf7710fd38484fb75475d5eb))
* **#6572:** the assertion guard repeats a reply that hit a closed connection ([#6599](https://github.com/stranske/Workflows/issues/6599)) ([eda696f](https://github.com/stranske/Workflows/commit/eda696f2392a8ed6551228babdfe99d41dc8ef9e))
* **#6617:** carry F1 reference-run wording upstream from Portable-Alpha-Extension-Model ([#6625](https://github.com/stranske/Workflows/issues/6625)) ([0069b17](https://github.com/stranske/Workflows/commit/0069b176fe4805559d422004a818122a84837577))
* **app-baseline-kit:** add golden extra for num_regression deps ([#6580](https://github.com/stranske/Workflows/issues/6580)) ([867da4e](https://github.com/stranske/Workflows/commit/867da4e51313c3d71312a94f29c23165042ace2b))
* **gate-fork-status:** defer same-repo Gate commit status after quota miss ([#6426](https://github.com/stranske/Workflows/issues/6426)) ([#6462](https://github.com/stranske/Workflows/issues/6462)) ([4ec439e](https://github.com/stranske/Workflows/commit/4ec439e28127e4fc01e6e76883e51a592ad9e035))
* **gate:** fail Gate when any upstream job fails (issue [#6425](https://github.com/stranske/Workflows/issues/6425)) ([#6583](https://github.com/stranske/Workflows/issues/6583)) ([87f3a47](https://github.com/stranske/Workflows/commit/87f3a47713dc40b398be5bdfa5a3fd5e8b5b0a89))
* **health-68:** measure sync coverage lease from oldest undelivered change ([#6036](https://github.com/stranske/Workflows/issues/6036)) ([#6364](https://github.com/stranske/Workflows/issues/6364)) ([57e0bc9](https://github.com/stranske/Workflows/commit/57e0bc904c832cebf8ce768274ce42004be519fc))
* **health-86:** order runs by latest attempt time so rerun success clears streak ([#6602](https://github.com/stranske/Workflows/issues/6602)) ([26b7378](https://github.com/stranske/Workflows/commit/26b737890a4ebf64a19328415420a50bcf7c0d98))
* **keepalive:** scope Additional PR tasks echo suppression to its section ([#6590](https://github.com/stranske/Workflows/issues/6590)) ([722e3fa](https://github.com/stranske/Workflows/commit/722e3fab59c71f83889cd17a5b1ad3745b8ce81c))
* **maint-68:** failed clone must not record no_changes ([#6553](https://github.com/stranske/Workflows/issues/6553)) ([#6609](https://github.com/stranske/Workflows/issues/6609)) ([92a365a](https://github.com/stranske/Workflows/commit/92a365aa0a56a4005f6340a61941e72a86a049f3))
* **maint-68:** report failed step, error excerpt, and failed repos in sync alarm ([#6515](https://github.com/stranske/Workflows/issues/6515)) ([#6601](https://github.com/stranske/Workflows/issues/6601)) ([9a3445f](https://github.com/stranske/Workflows/commit/9a3445f10bcab9003f04295ca708ed94b7908add))
* **maint-71:** campaign authorization with repo-local delivery checks_failed ([#6474](https://github.com/stranske/Workflows/issues/6474)) ([#6591](https://github.com/stranske/Workflows/issues/6591)) ([3fa2197](https://github.com/stranske/Workflows/commit/3fa21977072f1b426fbdcf54cfa96d81b278d1b6))
* **merge-gate:** evaluate check runs per check_suite so failing suites are not hidden ([#6586](https://github.com/stranske/Workflows/issues/6586)) ([#6620](https://github.com/stranske/Workflows/issues/6620)) ([0b20880](https://github.com/stranske/Workflows/commit/0b20880a10da4ac1ce8243d8dcbbe293a68b65f5))
* **renovate:** let lock refreshes use uv's age limit in eight more repos ([#6606](https://github.com/stranske/Workflows/issues/6606)) ([f394184](https://github.com/stranske/Workflows/commit/f394184658ca1c0172aa4dfabbc73d4e100a4176))
* **sync:** complete Maint 52 paired-wave verification for trip-planner ([#6231](https://github.com/stranske/Workflows/issues/6231)) ([#6376](https://github.com/stranske/Workflows/issues/6376)) ([0df9cd8](https://github.com/stranske/Workflows/commit/0df9cd8589715f94776384afb7e8d4c79947998c))
* **verifier:** block issue closure when a sibling PR is still open ([#6424](https://github.com/stranske/Workflows/issues/6424)) ([#6451](https://github.com/stranske/Workflows/issues/6451)) ([9ab1706](https://github.com/stranske/Workflows/commit/9ab1706394836cb9120cdcb6342e38409afa21b6))
* **weekly-metrics:** stop pinning github.token on download and tracker post ([#6532](https://github.com/stranske/Workflows/issues/6532)) ([#6610](https://github.com/stranske/Workflows/issues/6610)) ([f003e98](https://github.com/stranske/Workflows/commit/f003e9825d267658344f0c8a4adf380907040b3c))

## [1.67.1](https://github.com/stranske/Workflows/compare/v1.67.0...v1.67.1) (2026-12-29)


### Bug Fixes

* finish stranske/Workflows[#6353](https://github.com/stranske/Workflows/issues/6353) (closer repair) ([#6569](https://github.com/stranske/Workflows/issues/6569)) ([cf29e2c](https://github.com/stranske/Workflows/commit/cf29e2c29987ca08cb347366264c5914cfcf40ff))
* **health-44:** stop scanning repository artifacts ([#6548](https://github.com/stranske/Workflows/issues/6548)) ([21be4c8](https://github.com/stranske/Workflows/commit/21be4c896213ffc7ed0bc56a0ef2412ffd6e2ef2))
* **keepalive:** check dispatch refusals against the dispatched agent and honour forced retries ([#6574](https://github.com/stranske/Workflows/issues/6574)) ([0fb202f](https://github.com/stranske/Workflows/commit/0fb202f5b8de10f359dc1d4a453d08028ab9680d))
* **keepalive:** remove consumer gate-followups test-job placeholder ([#6434](https://github.com/stranske/Workflows/issues/6434)) ([#6570](https://github.com/stranske/Workflows/issues/6570)) ([31b75c5](https://github.com/stranske/Workflows/commit/31b75c568c4781de44908de5d92e4e43ad27f655))

## [1.67.0](https://github.com/stranske/Workflows/compare/v1.66.1...v1.67.0) (2026-12-28)


### Features

* **repo-review:** top-up files confirmed product session faults ([#6502](https://github.com/stranske/Workflows/issues/6502)) ([#6552](https://github.com/stranske/Workflows/issues/6552)) ([e426130](https://github.com/stranske/Workflows/commit/e4261307a6dc64330483d30147376a9f2007a432))


### Bug Fixes

* finish stranske/Workflows[#6135](https://github.com/stranske/Workflows/issues/6135) (closer repair) ([#6352](https://github.com/stranske/Workflows/issues/6352)) ([e7d7c40](https://github.com/stranske/Workflows/commit/e7d7c408d848074f5eaa460b15fcf24b3771e6c7))
* **gate:** run the Python tests when a lock file changes, and when asked to run everything ([#6546](https://github.com/stranske/Workflows/issues/6546)) ([28451cd](https://github.com/stranske/Workflows/commit/28451cd592d066c2b3b0557a42404c8aba040544))
* **maint-90:** match Node tests between the fixed and the reverted tree ([#6561](https://github.com/stranske/Workflows/issues/6561)) ([1d777d6](https://github.com/stranske/Workflows/commit/1d777d6109d533486fb79abc01ab948e0e52ccd2))
* strengthen [#6302](https://github.com/stranske/Workflows/issues/6302) coverage gap tests and verify deliberate breaks ([#6385](https://github.com/stranske/Workflows/issues/6385)) ([f68027d](https://github.com/stranske/Workflows/commit/f68027da7c9abe892c1dc98260b86281cdbe5cc1))
* **sync:** hold undeclared dev tools at the CI version during lock refreshes ([#6550](https://github.com/stranske/Workflows/issues/6550)) ([bcf57d4](https://github.com/stranske/Workflows/commit/bcf57d45d7cb4bc4082583ba353005534b92aff6))

## [1.66.1](https://github.com/stranske/Workflows/compare/v1.66.0...v1.66.1) (2026-12-28)


### Bug Fixes

* **maint-90:** recognize the second stock ending of Codex receipts ([#6537](https://github.com/stranske/Workflows/issues/6537)) ([061402a](https://github.com/stranske/Workflows/commit/061402a616ceaec499a64d3bb2dc92882f6d27a8))
* **sync:** let Renovate refresh every requirements.lock, and widen the uv age rule ([#6538](https://github.com/stranske/Workflows/issues/6538)) ([a1f8530](https://github.com/stranske/Workflows/commit/a1f85309a6dd7e3760e2b583f26bb6a4f2e53c5b))

## [1.66.0](https://github.com/stranske/Workflows/compare/v1.65.3...v1.66.0) (2026-12-28)


### Features

* **health-86:** report repeated Merge Sync PRs / Maint 52 failures ([#6480](https://github.com/stranske/Workflows/issues/6480)) ([d82bcb8](https://github.com/stranske/Workflows/commit/d82bcb83d81cd55b9f50c19f2d18c5614929811d))


### Bug Fixes

* **deps:** update non-major updates ([#6498](https://github.com/stranske/Workflows/issues/6498)) ([02663b4](https://github.com/stranske/Workflows/commit/02663b46999be849d4c1eceb50c9ee1c56df7f3a))
* **keepalive-sweep:** check out the receipt file that keepalive_loop.js needs ([#6488](https://github.com/stranske/Workflows/issues/6488)) ([3b2d543](https://github.com/stranske/Workflows/commit/3b2d54328211a38ca1a4ced2f4b0cb0c5b7d1b7c))
* **maint-68:** tolerate exhausted quota on health-71 check ([#6469](https://github.com/stranske/Workflows/issues/6469)) ([1a0d9d4](https://github.com/stranske/Workflows/commit/1a0d9d40d733f1c98752754c4d08ca03eb60c340))

## [1.65.3](https://github.com/stranske/Workflows/compare/v1.65.2...v1.65.3) (2026-12-28)


### Bug Fixes

* **keepalive:** drop progress-review and keep agent rounds ([#6423](https://github.com/stranske/Workflows/issues/6423)) ([#6460](https://github.com/stranske/Workflows/issues/6460)) ([2940fe0](https://github.com/stranske/Workflows/commit/2940fe04b99f2cb0b89195dfed8f58a94eb6771c))

## [1.65.2](https://github.com/stranske/Workflows/compare/v1.65.1...v1.65.2) (2026-12-28)


### Bug Fixes

* **health-71:** align sync stale threshold with Maint 68 cadence ([#6410](https://github.com/stranske/Workflows/issues/6410)) ([afd4f7a](https://github.com/stranske/Workflows/commit/afd4f7ab8e10a8062570652ce1afc4389db33493))
* **issue-bridge:** apply the issue author rule in the shared bridge ([#6456](https://github.com/stranske/Workflows/issues/6456)) ([dbd74f6](https://github.com/stranske/Workflows/commit/dbd74f668e79316b33a1316cc6c81f8c921fe51f))
* **keepalive:** strip line refs from scope path patterns (Closes [#6413](https://github.com/stranske/Workflows/issues/6413)) ([#6441](https://github.com/stranske/Workflows/issues/6441)) ([afa8dec](https://github.com/stranske/Workflows/commit/afa8dec79c2cefbc9e6eb94a853360249c96dcbb))
* **maint-68:** continue Maint 71 handover after partial sync failures ([#6428](https://github.com/stranske/Workflows/issues/6428)) ([#6463](https://github.com/stranske/Workflows/issues/6463)) ([5dd1042](https://github.com/stranske/Workflows/commit/5dd10429d1525e7608b92c3170b3b0afb25b161b))
* **sync:** wire Maint 68 to preserve product edits in template copy ([#6134](https://github.com/stranske/Workflows/issues/6134)) ([#6366](https://github.com/stranske/Workflows/issues/6366)) ([b346f01](https://github.com/stranske/Workflows/commit/b346f01d0865bac836aa0a277b2c5f2908b48111))

## [1.65.1](https://github.com/stranske/Workflows/compare/v1.65.0...v1.65.1) (2026-12-27)


### Bug Fixes

* **user-review:** count review markers only from the publishing account ([#6399](https://github.com/stranske/Workflows/issues/6399)) ([8529b1e](https://github.com/stranske/Workflows/commit/8529b1e44e665b7574ca49f47bbe2a7536e1285f))

## [1.65.0](https://github.com/stranske/Workflows/compare/v1.64.4...v1.65.0) (2026-12-27)


### Features

* add test reversal detection for user review threads ([#6308](https://github.com/stranske/Workflows/issues/6308)) ([632d6a3](https://github.com/stranske/Workflows/commit/632d6a39f76ad1676e7759ac4b9453021cd9b15f))


### Bug Fixes

* preserve assertion checks in surviving tests ([#6386](https://github.com/stranske/Workflows/issues/6386)) ([a1f20f9](https://github.com/stranske/Workflows/commit/a1f20f91f722f16aa120d6a444d0e7470d2765d6))
* **sync:** check out .github/codex before compiling the sync manifest ([#6379](https://github.com/stranske/Workflows/issues/6379)) ([8096a6d](https://github.com/stranske/Workflows/commit/8096a6daea037d38b102a8d1573b59738939527b))
* **sync:** let mypy narrow test functions in check_test_reversal ([#6387](https://github.com/stranske/Workflows/issues/6387)) ([21c8e48](https://github.com/stranske/Workflows/commit/21c8e48f3afc1561141080b6d13b646b9d2ae36a))
* **sync:** load the Workflows-only acceptance module dynamically ([#6384](https://github.com/stranske/Workflows/issues/6384)) ([2142950](https://github.com/stranske/Workflows/commit/2142950c77fe5221af252d15f089b2bc8af7c1ea))

## [1.64.4](https://github.com/stranske/Workflows/compare/v1.64.3...v1.64.4) (2026-12-27)


### Bug Fixes

* **evidence:** rebind shebang acceptance after [#6346](https://github.com/stranske/Workflows/issues/6346) deliberate-break bytes ([#6348](https://github.com/stranske/Workflows/issues/6348)) ([#6350](https://github.com/stranske/Workflows/issues/6350)) ([157880c](https://github.com/stranske/Workflows/commit/157880c924b8492a78c42d16e7110aa2654f3eb0))
* **renovate:** leave deliberate Python 3.13 jobs alone ([#6378](https://github.com/stranske/Workflows/issues/6378)) ([2912e62](https://github.com/stranske/Workflows/commit/2912e627227adb9c4d0e6c41cd3f4a1f1508946f))

## [1.64.3](https://github.com/stranske/Workflows/compare/v1.64.2...v1.64.3) (2026-12-27)


### Bug Fixes

* **sync:** add the uv age limit beside an existing [tool.uv.pip] table ([#6371](https://github.com/stranske/Workflows/issues/6371)) ([f557c44](https://github.com/stranske/Workflows/commit/f557c44eeb2f69f7b9ffe5f6299adb66897756e3))

## [1.64.2](https://github.com/stranske/Workflows/compare/v1.64.1...v1.64.2) (2026-12-27)


### Bug Fixes

* **maint71:** base-refresh head evidence and forced restage ([#6319](https://github.com/stranske/Workflows/issues/6319)) ([6f62b91](https://github.com/stranske/Workflows/commit/6f62b91bace9b3173bfae6a1ea2c2e074d1d1bfe))

## [1.64.1](https://github.com/stranske/Workflows/compare/v1.64.0...v1.64.1) (2026-12-27)


### Bug Fixes

* **repo-review:** validate round-1 candidate scope at schema gate ([#6360](https://github.com/stranske/Workflows/issues/6360)) ([4cbd5bc](https://github.com/stranske/Workflows/commit/4cbd5bc4418f8e03b6abc74584676244416f9468))

## [1.64.0](https://github.com/stranske/Workflows/compare/v1.63.1...v1.64.0) (2026-12-27)


### Features

* deliver experiment tick-1798339418-stranske-workflows-6301 ([#6327](https://github.com/stranske/Workflows/issues/6327)) ([43a3db3](https://github.com/stranske/Workflows/commit/43a3db366978cf2c27294b438c0351c6246a8de6))

## [1.63.1](https://github.com/stranske/Workflows/compare/v1.63.0...v1.63.1) (2026-12-27)


### Bug Fixes

* **agents-guard:** clear ineligible foreign-receipt reds and re-evaluate mid-flight label changes ([#6135](https://github.com/stranske/Workflows/issues/6135)) ([79c39a1](https://github.com/stranske/Workflows/commit/79c39a10bd82079605c5741789ef5ca1e52aada4))

## [1.63.0](https://github.com/stranske/Workflows/compare/v1.62.6...v1.63.0) (2026-12-27)


### Features

* **repo-review:** add extend candidate support for issue [#6075](https://github.com/stranske/Workflows/issues/6075) ([#6316](https://github.com/stranske/Workflows/issues/6316)) ([40cd5e8](https://github.com/stranske/Workflows/commit/40cd5e82422e05083ae503eedf3dea7f660d3f84))

## [1.62.6](https://github.com/stranske/Workflows/compare/v1.62.5...v1.62.6) (2026-12-27)


### Bug Fixes

* **sync-core:** require finding identity before reopening handoff issues ([#6333](https://github.com/stranske/Workflows/issues/6333)) ([302d887](https://github.com/stranske/Workflows/commit/302d887bd9333d1290a5ad6c914a166529efa0de))

## [1.62.5](https://github.com/stranske/Workflows/compare/v1.62.4...v1.62.5) (2026-12-27)


### Bug Fixes

* **health-83:** fingerprint the result, edit the latest report when only numbers move ([#6043](https://github.com/stranske/Workflows/issues/6043)) ([#6329](https://github.com/stranske/Workflows/issues/6329)) ([3a57311](https://github.com/stranske/Workflows/commit/3a57311e21911b71d553e35780eee484b54b611a))
* require compatible uv for dev-tool sync ([#6331](https://github.com/stranske/Workflows/issues/6331)) ([f24eca8](https://github.com/stranske/Workflows/commit/f24eca835792fd45adcc12e0f818ebb784d7e60a))

## [1.62.4](https://github.com/stranske/Workflows/compare/v1.62.3...v1.62.4) (2026-12-27)


### Bug Fixes

* **#6315:** finish closer repair — remaining coverage gaps and langsmith empty-alias fix ([#6330](https://github.com/stranske/Workflows/issues/6330)) ([6f9ab7e](https://github.com/stranske/Workflows/commit/6f9ab7e1a7bed9cd9618a850365944aee5467751))
* **runners:** share agent-run-base, refpacks, and runner_lib scripts ([#6144](https://github.com/stranske/Workflows/issues/6144)) ([#6322](https://github.com/stranske/Workflows/issues/6322)) ([c036bc7](https://github.com/stranske/Workflows/commit/c036bc7a5815be860bab299adfed2624ae36b043))

## [1.62.3](https://github.com/stranske/Workflows/compare/v1.62.2...v1.62.3) (2026-12-27)


### Bug Fixes

* **maint-71:** one unreadable consumer no longer stops other repos' base refreshes ([#6314](https://github.com/stranske/Workflows/issues/6314)) ([b478f0d](https://github.com/stranske/Workflows/commit/b478f0dfea406ca877f3d898f8b5d692306586a1))

## [1.62.2](https://github.com/stranske/Workflows/compare/v1.62.1...v1.62.2) (2026-12-27)


### Bug Fixes

* **#6290:** queue agreed round-2 items for top-up repos ([#6306](https://github.com/stranske/Workflows/issues/6306)) ([0c9853e](https://github.com/stranske/Workflows/commit/0c9853ef77f7e559d8d691f3d5952118571316f8))

## [1.62.1](https://github.com/stranske/Workflows/compare/v1.62.0...v1.62.1) (2026-12-26)


### Bug Fixes

* **codex-run:** keep Run Codex script under GitHub's expression limit ([#6284](https://github.com/stranske/Workflows/issues/6284)) ([9fb20d9](https://github.com/stranske/Workflows/commit/9fb20d9b0ee759f72d78e564e91a3c600027f4cc)), refs [#6282](https://github.com/stranske/Workflows/issues/6282)

## [1.62.0](https://github.com/stranske/Workflows/compare/v1.61.7...v1.62.0) (2026-12-26)


### Features

* **gate:** blocker summary with first log error ([#6140](https://github.com/stranske/Workflows/issues/6140)) ([3811bb8](https://github.com/stranske/Workflows/commit/3811bb83dc0260de694b52cdcbd3e57cc946b9f8))

## [1.61.7](https://github.com/stranske/Workflows/compare/v1.61.6...v1.61.7) (2026-12-26)


### Bug Fixes

* **issue-format:** ignore action and repo names as cited paths ([#6120](https://github.com/stranske/Workflows/issues/6120)) ([bdb5f4e](https://github.com/stranske/Workflows/commit/bdb5f4e5a2a93784d6f52c801e04248a008ce393))
* **keepalive:** lazy-load [#6054](https://github.com/stranske/Workflows/issues/6054) acceptance for consumer sync layouts ([#6273](https://github.com/stranske/Workflows/issues/6273)) ([1a1dd2f](https://github.com/stranske/Workflows/commit/1a1dd2fe84c231ed197e0b94ec06181e131329ec))

## [1.61.6](https://github.com/stranske/Workflows/compare/v1.61.5...v1.61.6) (2026-12-26)


### Bug Fixes

* **langsmith-fleet:** roll aliased surfaces into canonical registry rows ([#6044](https://github.com/stranske/Workflows/issues/6044)) ([#6267](https://github.com/stranske/Workflows/issues/6267)) ([e0edf3f](https://github.com/stranske/Workflows/commit/e0edf3f098b7510aacea60a2d80dfac26cc75261))

## [1.61.5](https://github.com/stranske/Workflows/compare/v1.61.4...v1.61.5) (2026-12-26)


### Bug Fixes

* **maint-76:** skip unlabelled PR jobs before runner allocation ([#6215](https://github.com/stranske/Workflows/issues/6215)) ([97407ad](https://github.com/stranske/Workflows/commit/97407ade60da7bd85842517fbb4891b557027292))

## [1.61.4](https://github.com/stranske/Workflows/compare/v1.61.3...v1.61.4) (2026-12-26)


### Bug Fixes

* **ci:** declare explicit read permissions on eight workflows ([#6050](https://github.com/stranske/Workflows/issues/6050)) ([#6192](https://github.com/stranske/Workflows/issues/6192)) ([d94760b](https://github.com/stranske/Workflows/commit/d94760bea4f3d0c3341428a28c60a8c863b5e831))
* **verifier:** union PR refs with labelled issue runs ([#6259](https://github.com/stranske/Workflows/issues/6259)) ([90afdef](https://github.com/stranske/Workflows/commit/90afdefec296e194c97d7f493e4b2e672f5fae53))

## [1.61.3](https://github.com/stranske/Workflows/compare/v1.61.2...v1.61.3) (2026-12-26)


### Bug Fixes

* **ci:** retry setup-uv once in reusable Python CI ([#6109](https://github.com/stranske/Workflows/issues/6109)) ([#6204](https://github.com/stranske/Workflows/issues/6204)) ([39df12b](https://github.com/stranske/Workflows/commit/39df12b26e0ac36fe3b7f3728f22c81f1d00bf93))
* **runners:** keep agent work when GitHub refuses a workflow file ([#6138](https://github.com/stranske/Workflows/issues/6138)) ([5ab1e9e](https://github.com/stranske/Workflows/commit/5ab1e9eb899617b779dd016c7656d85b8a12061d))
* **sync:** keep product edits instead of overwriting them in template copies ([#6134](https://github.com/stranske/Workflows/issues/6134)) ([#6209](https://github.com/stranske/Workflows/issues/6209)) ([a22218b](https://github.com/stranske/Workflows/commit/a22218bc8043cf45f551c07465440f0555a79bbd))

## [1.61.2](https://github.com/stranske/Workflows/compare/v1.61.1...v1.61.2) (2026-12-26)


### Bug Fixes

* **agents-guard:** allow agents-auto-label.yml removal ([#6174](https://github.com/stranske/Workflows/issues/6174)) ([#6257](https://github.com/stranske/Workflows/issues/6257)) ([561589f](https://github.com/stranske/Workflows/commit/561589f782328d9672fa4114b937a984e6aee70d))

## [1.61.1](https://github.com/stranske/Workflows/compare/v1.61.0...v1.61.1) (2026-12-26)


### Bug Fixes

* **maint-68:** a running delivery does not yield to a queued delivery ([#6240](https://github.com/stranske/Workflows/issues/6240)) ([f0dd757](https://github.com/stranske/Workflows/commit/f0dd757ecbd14dbc6093f8e3ea4e61c06c19c46f))

## [1.61.0](https://github.com/stranske/Workflows/compare/v1.60.2...v1.61.0) (2026-12-26)


### Features

* deliver experiment tick-1798206548-stranske-workflows-6216 ([#6229](https://github.com/stranske/Workflows/issues/6229)) ([ad917b5](https://github.com/stranske/Workflows/commit/ad917b5e9692a8af100c7704ea5693ebbfb153c6))


### Bug Fixes

* Agents Guard wakeup ends cleanly when its PR already merged ([#6244](https://github.com/stranske/Workflows/issues/6244)) ([d8bc505](https://github.com/stranske/Workflows/commit/d8bc5056acd9c1e0a6fb92d3d429adeb73a3a8c7))
* **gate:** scope acceptance-criteria label token, skip redundant API calls ([#6230](https://github.com/stranske/Workflows/issues/6230)) ([#6234](https://github.com/stranske/Workflows/issues/6234)) ([6b9d086](https://github.com/stranske/Workflows/commit/6b9d086047741f5b1380987fa17736a8143ab162))
* **maint-68:** fail summary when target repos have no sync result ([#6051](https://github.com/stranske/Workflows/issues/6051)) ([#6237](https://github.com/stranske/Workflows/issues/6237)) ([5156e27](https://github.com/stranske/Workflows/commit/5156e2792c455608b66942da8103b1653a16d101))

## [1.60.2](https://github.com/stranske/Workflows/compare/v1.60.1...v1.60.2) (2026-12-25)


### Bug Fixes

* **sync:** print cause on guard failures ([#6190](https://github.com/stranske/Workflows/issues/6190)) ([b09b85a](https://github.com/stranske/Workflows/commit/b09b85a1c552bbc51df2a1d84a02f59616308b0e))

## [1.60.1](https://github.com/stranske/Workflows/compare/v1.60.0...v1.60.1) (2026-12-25)


### Bug Fixes

* **#6184:** keep acceptance helper out of synced runner_lib ([#6226](https://github.com/stranske/Workflows/issues/6226)) ([1994693](https://github.com/stranske/Workflows/commit/19946933691a0cc20126b8ae51a7590809a4c346))
* **docs:** repair operator doc links ([#6047](https://github.com/stranske/Workflows/issues/6047)) ([818aac0](https://github.com/stranske/Workflows/commit/818aac0de91d1674e3de0fbe5e02b413f80374ed))
* finish consumer registration guide checks ([#6225](https://github.com/stranske/Workflows/issues/6225)) ([38486ab](https://github.com/stranske/Workflows/commit/38486abfd0183618279047bc3b6f566621889eb6))
* finish stranske/Workflows[#6047](https://github.com/stranske/Workflows/issues/6047) (closer repair) ([#6235](https://github.com/stranske/Workflows/issues/6235)) ([9e1506d](https://github.com/stranske/Workflows/commit/9e1506d8d1cf2fe154906b9a6011348a88b08393))
* **sync:** credit merged deliveries in campaign no-change evidence gate ([#6203](https://github.com/stranske/Workflows/issues/6203)) ([7fab8b3](https://github.com/stranske/Workflows/commit/7fab8b3991a8dc0c4e16b0a5da7168dfb2fe742a))
* **workflows:** constrain trust-gate labeled fallback to agent: labels ([#6227](https://github.com/stranske/Workflows/issues/6227)) ([f6f0922](https://github.com/stranske/Workflows/commit/f6f09222baa06f0544bad70f7edee3e5984ada6d))

## [1.60.0](https://github.com/stranske/Workflows/compare/v1.59.0...v1.60.0) (2026-12-25)


### Features

* **docs-drift:** file the worst page's repair in every repository, one at a time ([#6218](https://github.com/stranske/Workflows/issues/6218)) ([de6a9e3](https://github.com/stranske/Workflows/commit/de6a9e33d22d7c2905f3ffda5f36e287ae0e7c20))


### Bug Fixes

* **maint-71:** use x-ratelimit-reset or 60s pause for rate limits without retry-after ([#6191](https://github.com/stranske/Workflows/issues/6191)) ([b11fa5e](https://github.com/stranske/Workflows/commit/b11fa5ebfe7d2bf7417aa3ac0744d126bbe75831))
* **maint-77:** keep the pin issue open when a catalog was not read ([#6185](https://github.com/stranske/Workflows/issues/6185)) ([#6220](https://github.com/stranske/Workflows/issues/6220)) ([664e58d](https://github.com/stranske/Workflows/commit/664e58d4c716f06fcdc64c4fcb020731d20c2a86))
* **workflows:** drop dispatch inputs nothing reads ([#6046](https://github.com/stranske/Workflows/issues/6046)) ([#6189](https://github.com/stranske/Workflows/issues/6189)) ([1e0b7ec](https://github.com/stranske/Workflows/commit/1e0b7ec774f1c34b014081dc29417604063d0297))

## [1.59.0](https://github.com/stranske/Workflows/compare/v1.58.2...v1.59.0) (2026-12-25)


### Features

* **health-83:** refresh tracker summary block in issue body ([#6069](https://github.com/stranske/Workflows/issues/6069)) ([#6198](https://github.com/stranske/Workflows/issues/6198)) ([64e35b7](https://github.com/stranske/Workflows/commit/64e35b74696257f6e4a4d733a18e2212dce97665))

## [1.58.2](https://github.com/stranske/Workflows/compare/v1.58.1...v1.58.2) (2026-12-25)


### Bug Fixes

* **keepalive:** consumer agent:retry recovery matches comments ([#6034](https://github.com/stranske/Workflows/issues/6034)) ([#6123](https://github.com/stranske/Workflows/issues/6123)) ([6dd90ff](https://github.com/stranske/Workflows/commit/6dd90ff009b0aaf7e877f430df8ba6ee312668b7))

## [1.58.1](https://github.com/stranske/Workflows/compare/v1.58.0...v1.58.1) (2026-12-25)


### Bug Fixes

* finish stranske/Workflows[#4338](https://github.com/stranske/Workflows/issues/4338) (closer repair) ([#6188](https://github.com/stranske/Workflows/issues/6188)) ([31eb5dc](https://github.com/stranske/Workflows/commit/31eb5dc8ec4acec4be775320bd0e44f8a1e32e2d))

## [1.58.0](https://github.com/stranske/Workflows/compare/v1.57.2...v1.58.0) (2026-12-24)


### Features

* **agents:** retire the pre-agent capability check ([#6180](https://github.com/stranske/Workflows/issues/6180)) ([6dc51e8](https://github.com/stranske/Workflows/commit/6dc51e8e138d7fb05183147a95efd8c7f13c3a4d))


### Bug Fixes

* **verifier:** authenticate the retained PR 10 no-judge result ([#6181](https://github.com/stranske/Workflows/issues/6181)) ([ecfc7d8](https://github.com/stranske/Workflows/commit/ecfc7d8e58fcd78bd0b6fef87788fd3655ced6b4))

## [1.57.2](https://github.com/stranske/Workflows/compare/v1.57.1...v1.57.2) (2026-12-24)


### Bug Fixes

* **#6106:** check out public Workflows helpers with github.token ([#6156](https://github.com/stranske/Workflows/issues/6156)) ([b049bee](https://github.com/stranske/Workflows/commit/b049bee9483ead714864c2549ade69b9951897da))

## [1.57.1](https://github.com/stranske/Workflows/compare/v1.57.0...v1.57.1) (2026-12-24)


### Bug Fixes

* finish stranske/Workflows[#6108](https://github.com/stranske/Workflows/issues/6108) (closer repair) ([#6176](https://github.com/stranske/Workflows/issues/6176)) ([0caa3b5](https://github.com/stranske/Workflows/commit/0caa3b5f973ec2e9856a5f6df8543d4de690093b))

## [1.57.0](https://github.com/stranske/Workflows/compare/v1.56.3...v1.57.0) (2026-12-24)


### Features

* **maint-68:** twice-weekly template sync cadence, urgent_reason guard, and 108h drift lease ([#6150](https://github.com/stranske/Workflows/issues/6150)) ([deaf705](https://github.com/stranske/Workflows/commit/deaf705e2b0379ef44ef33118e85258c4d9047f8))


### Bug Fixes

* **keepalive:** guard cancelled-gate recovery lease retry on tasks remaining ([#6152](https://github.com/stranske/Workflows/issues/6152)) ([4d118c3](https://github.com/stranske/Workflows/commit/4d118c3756f59505419685cedd61b77d3c53a528))
* **repo-review:** bind packet feedback lines to the current converged set ([#6151](https://github.com/stranske/Workflows/issues/6151)) ([35fdf40](https://github.com/stranske/Workflows/commit/35fdf4033e8f444c2c7e2c7d920a4e75b6326b14))

## [1.56.3](https://github.com/stranske/Workflows/compare/v1.56.2...v1.56.3) (2026-12-24)


### Bug Fixes

* **workflows:** stop autofix and bot-comment dispatch when agents:paused is set ([#6149](https://github.com/stranske/Workflows/issues/6149)) ([921adde](https://github.com/stranske/Workflows/commit/921addeca75279461bc3141e7218cfdeed3d422a))

## [1.56.2](https://github.com/stranske/Workflows/compare/v1.56.1...v1.56.2) (2026-12-24)


### Bug Fixes

* **docs:** correct new-consumer setup sync command and inventories ([#6122](https://github.com/stranske/Workflows/issues/6122)) ([ea4520e](https://github.com/stranske/Workflows/commit/ea4520e595cfaed3fb302d2376b74463d3a4e8bb))

## [1.56.1](https://github.com/stranske/Workflows/compare/v1.56.0...v1.56.1) (2026-12-23)


### Bug Fixes

* **#6026:** Dispatch bot-comment handler pull_requests write scope ([#6062](https://github.com/stranske/Workflows/issues/6062)) ([a88997b](https://github.com/stranske/Workflows/commit/a88997b5820781ffa9d1fd0b8c8d6bdcfecd606a))
* **#6094:** fetch bot-comment installation grants from Workflows source ([#6096](https://github.com/stranske/Workflows/issues/6096)) ([3792a79](https://github.com/stranske/Workflows/commit/3792a79a9bde20ef4e81a5fe9df23c01f26d02e9))
* **gate:** retry consumer commit status after token-balancer refusal ([#6061](https://github.com/stranske/Workflows/issues/6061)) ([1ad46c2](https://github.com/stranske/Workflows/commit/1ad46c288ff3c7388f4e140c3ca23b9d985c7bba))
* **health-46:** escalate open Codex auth alerts on status change ([#6077](https://github.com/stranske/Workflows/issues/6077)) ([60a32c9](https://github.com/stranske/Workflows/commit/60a32c977fae9340b0141703aa2c8d7386f86fa8))
* **keepalive:** count delegation cooldown from recorded attempts and exit on 3 consecutive failures ([#6021](https://github.com/stranske/Workflows/issues/6021)) ([#6063](https://github.com/stranske/Workflows/issues/6063)) ([037a447](https://github.com/stranske/Workflows/commit/037a447e260d1a04d6259de368030382b3ab1604))
* **keepalive:** pause evaluate at agent failure threshold until release ([#6070](https://github.com/stranske/Workflows/issues/6070)) ([6c45022](https://github.com/stranske/Workflows/commit/6c45022b311af58457eb39c35eb781c8d2ddef98))
* **keepalive:** preserve threshold pause on deferred transient preflight ([#6099](https://github.com/stranske/Workflows/issues/6099)) ([3e7bf20](https://github.com/stranske/Workflows/commit/3e7bf20ae9b4ed7d2ef4c0c1fb33c9fd71022735))
* **keepalive:** reset attempts_since_switch on explicit agent change ([#6087](https://github.com/stranske/Workflows/issues/6087)) ([ce2c026](https://github.com/stranske/Workflows/commit/ce2c0269241f82ca9fd2a546a403e1dd7b8c8555))
* **keepalive:** retry deferred recovery lease when gate is cancelled at failure threshold ([#6092](https://github.com/stranske/Workflows/issues/6092)) ([69ea939](https://github.com/stranske/Workflows/commit/69ea9395e1abdabd957f1ccdeb8e2983042a2464))
* **maint-52:** order and pair cross-repo dev-pin waves via config ([#6033](https://github.com/stranske/Workflows/issues/6033)) ([#6088](https://github.com/stranske/Workflows/issues/6088)) ([029950b](https://github.com/stranske/Workflows/commit/029950b403d1c6ffab50269bcb32903cc6478f32))
* **maint-52:** use separate artifact for paired wave assets ([#6110](https://github.com/stranske/Workflows/issues/6110)) ([43d41d3](https://github.com/stranske/Workflows/commit/43d41d38b143e7ba8b74af9436af4ac9dde9d2dd)), refs [#6033](https://github.com/stranske/Workflows/issues/6033)
* **maint-82:** carry campaign no-change evidence into prepared commits (closes [#6027](https://github.com/stranske/Workflows/issues/6027)) ([#6057](https://github.com/stranske/Workflows/issues/6057)) ([2958822](https://github.com/stranske/Workflows/commit/29588223fd6f1878fa62ec3a79a6eba8ad55346a))
* **maint-94:** publish interop refresh PRs without invalid gh --ready ([#6059](https://github.com/stranske/Workflows/issues/6059)) ([2f38b4d](https://github.com/stranske/Workflows/commit/2f38b4d6b6c93ca2eed7397e315230bfb6c1964a))
* **maint-94:** use valid gh --jq for merge-step PR body (closes [#6093](https://github.com/stranske/Workflows/issues/6093)) ([#6095](https://github.com/stranske/Workflows/issues/6095)) ([b7831db](https://github.com/stranske/Workflows/commit/b7831db70ffa74fa7413422d3f4492eb2056090e))
* **maint68:** do not credit suppressed reconciliation runs as fleet delivery ([#6091](https://github.com/stranske/Workflows/issues/6091)) ([#6100](https://github.com/stranske/Workflows/issues/6100)) ([a76e6e0](https://github.com/stranske/Workflows/commit/a76e6e0c43b8d24a5b14167da5feb1a72de2477d))
* **maint68:** refresh digest over all registered consumers ([#6024](https://github.com/stranske/Workflows/issues/6024)) ([#6058](https://github.com/stranske/Workflows/issues/6058)) ([f1ae177](https://github.com/stranske/Workflows/commit/f1ae177ed22f6aa7cff2a3a617b4a8bd1bf2ca35))
* **verifier:** recognise agents-workflows-bot Gate status comments ([#6105](https://github.com/stranske/Workflows/issues/6105)) ([5043b9a](https://github.com/stranske/Workflows/commit/5043b9a9448603713d5f9e58b0ca32e79039cefe))

## [1.56.0](https://github.com/stranske/Workflows/compare/v1.55.9...v1.56.0) (2026-12-23)


### Features

* **interop:** end returns recipe with a Deliverable-Render return-statistics page ([#6006](https://github.com/stranske/Workflows/issues/6006)) ([#6016](https://github.com/stranske/Workflows/issues/6016)) ([e1dc4c8](https://github.com/stranske/Workflows/commit/e1dc4c80b5ec94e3578395f1ff96367787ffef8b))


### Bug Fixes

* **gate-summary:** report failed seal job instead of "exact head sealed" ([#6014](https://github.com/stranske/Workflows/issues/6014)) ([2f87464](https://github.com/stranske/Workflows/commit/2f87464bbb871186e290a894b56f5d1639e2826f))
* **workflows:** skip chain-check on ineligible terminal PASS ([#6012](https://github.com/stranske/Workflows/issues/6012)) ([#6013](https://github.com/stranske/Workflows/issues/6013)) ([1bae325](https://github.com/stranske/Workflows/commit/1bae325ec73749fd4d99f0293895484699a132fd))

## [1.55.9](https://github.com/stranske/Workflows/compare/v1.55.8...v1.55.9) (2026-12-22)


### Bug Fixes

* **interop:** validate A17 computed_from input with validate_fact_sets ([#6000](https://github.com/stranske/Workflows/issues/6000)) ([20a1839](https://github.com/stranske/Workflows/commit/20a1839c169789b82cc45fb50507779872f7450a))

## [1.55.8](https://github.com/stranske/Workflows/compare/v1.55.7...v1.55.8) (2026-12-22)


### Bug Fixes

* **sync:** use named exception tuple in interop_self_check for py3.14+ Black ([#5995](https://github.com/stranske/Workflows/issues/5995)) ([#5996](https://github.com/stranske/Workflows/issues/5996)) ([93ca805](https://github.com/stranske/Workflows/commit/93ca8058c08095f39a41af934534a0d5dd80d066))

## [1.55.7](https://github.com/stranske/Workflows/compare/v1.55.6...v1.55.7) (2026-12-21)


### Bug Fixes

* **ci:** restore exact create-github-app-token pin guards ([#5989](https://github.com/stranske/Workflows/issues/5989)) ([#5992](https://github.com/stranske/Workflows/issues/5992)) ([5752012](https://github.com/stranske/Workflows/commit/57520122634fb5c8f5e3cced6c106f366c4a513c))

## [1.55.6](https://github.com/stranske/Workflows/compare/v1.55.5...v1.55.6) (2026-12-21)


### Bug Fixes

* **ci:** align guards with Renovate create-github-app-token pin ([#5989](https://github.com/stranske/Workflows/issues/5989)) ([#5990](https://github.com/stranske/Workflows/issues/5990)) ([49eea6e](https://github.com/stranske/Workflows/commit/49eea6ecc6addd7b4eda97255976010027597eb6))

## [1.55.5](https://github.com/stranske/Workflows/compare/v1.55.4...v1.55.5) (2026-12-21)


### Bug Fixes

* **gate:** report failing diagnostics for issue [#5876](https://github.com/stranske/Workflows/issues/5876) ([#5878](https://github.com/stranske/Workflows/issues/5878)) ([8f0391f](https://github.com/stranske/Workflows/commit/8f0391f3b926a2b4592defb3811f1fc4b4422870))

## [1.55.4](https://github.com/stranske/Workflows/compare/v1.55.3...v1.55.4) (2026-12-21)


### Bug Fixes

* **deps:** update non-major updates ([#5974](https://github.com/stranske/Workflows/issues/5974)) ([1bf3a6b](https://github.com/stranske/Workflows/commit/1bf3a6b5d37d6bf66b358e9d5ee31481da146ba5))
* **verifier:** keep the Codex CLI pin in lockstep ([#5976](https://github.com/stranske/Workflows/issues/5976)) ([f4a0400](https://github.com/stranske/Workflows/commit/f4a0400a2d7a91d58f19879b56639c985d40721e))

## [1.55.3](https://github.com/stranske/Workflows/compare/v1.55.2...v1.55.3) (2026-12-17)


### Bug Fixes

* **deps:** update non-major updates ([#5944](https://github.com/stranske/Workflows/issues/5944)) ([7fa7fae](https://github.com/stranske/Workflows/commit/7fa7fae36f83e5399096ffd6238db7e65bcc23dc))

## [1.55.2](https://github.com/stranske/Workflows/compare/v1.55.1...v1.55.2) (2026-12-17)


### Bug Fixes

* **verifier:** align Codex CLI pin to 0.177.4 ([#5954](https://github.com/stranske/Workflows/issues/5954)) ([e546586](https://github.com/stranske/Workflows/commit/e546586abeb3e8c045b2095ffdda87489925806d))

## [1.55.1](https://github.com/stranske/Workflows/compare/v1.55.0...v1.55.1) (2026-12-13)


### Bug Fixes

* **maint-77, maint-79:** a cancelled duplicate guard run no longer latches bot-PR auto-merge ([#5936](https://github.com/stranske/Workflows/issues/5936)) ([25e43d9](https://github.com/stranske/Workflows/commit/25e43d998eea88b7d9cf16bead421ddbf240d5c7))

## [1.55.0](https://github.com/stranske/Workflows/compare/v1.54.8...v1.55.0) (2026-12-12)


### Features

* **model-pins:** check the fleet repositories' own model pins ([#5923](https://github.com/stranske/Workflows/issues/5923)) ([7f4e890](https://github.com/stranske/Workflows/commit/7f4e890c4446b65de02d45224604be0dafc60fdc))

## [1.54.8](https://github.com/stranske/Workflows/compare/v1.54.7...v1.54.8) (2026-12-12)


### Bug Fixes

* **model-pins:** check API pathways and Gemini API pins, not only CLI pins ([#5918](https://github.com/stranske/Workflows/issues/5918)) ([c28dec7](https://github.com/stranske/Workflows/commit/c28dec7bdabd8c47f437678393b772596ac8c6bb))
* **model-table:** hosted gemini takes the same model ids as local ([#5915](https://github.com/stranske/Workflows/issues/5915)) ([3013278](https://github.com/stranske/Workflows/commit/301327879fa458d749b21ad339fa5954b7f819b5))

## [1.54.7](https://github.com/stranske/Workflows/compare/v1.54.6...v1.54.7) (2026-12-12)


### Bug Fixes

* **runners:** Surface merge conflicts finds the base branch on dispatched rounds ([#5914](https://github.com/stranske/Workflows/issues/5914)) ([ba9a1af](https://github.com/stranske/Workflows/commit/ba9a1af6034c180016c8158104dc68390ed6ed19))

## [1.54.6](https://github.com/stranske/Workflows/compare/v1.54.5...v1.54.6) (2026-12-12)


### Bug Fixes

* enforce identity map manager and timestamp rules ([#5912](https://github.com/stranske/Workflows/issues/5912)) ([1f0fc46](https://github.com/stranske/Workflows/commit/1f0fc46eb38d545b6d8935e8134a26fade82e430))

## [1.54.5](https://github.com/stranske/Workflows/compare/v1.54.4...v1.54.5) (2026-12-12)


### Bug Fixes

* **cursor:** a failed earlier step no longer blocks a ready Cursor CLI (regression from [#5904](https://github.com/stranske/Workflows/issues/5904)) ([#5909](https://github.com/stranske/Workflows/issues/5909)) ([5c2173f](https://github.com/stranske/Workflows/commit/5c2173fb5cc601664aa6e90440bb7d26d0a6fb6b))

## [1.54.4](https://github.com/stranske/Workflows/compare/v1.54.3...v1.54.4) (2026-12-12)


### Bug Fixes

* **sync:** ship identity-map schema with validate_run_contract ([#5898](https://github.com/stranske/Workflows/issues/5898)) ([682fd57](https://github.com/stranske/Workflows/commit/682fd57a8d48802909d18523d75d53751f658089))

## [1.54.3](https://github.com/stranske/Workflows/compare/v1.54.2...v1.54.3) (2026-12-11)


### Bug Fixes

* **renovate:** keep the fleet's Python runtime inside the CI policy ([#5889](https://github.com/stranske/Workflows/issues/5889)) ([8ccfe22](https://github.com/stranske/Workflows/commit/8ccfe22117c26e5a119fc275a486c7a4dacbeb4f))

## [1.54.2](https://github.com/stranske/Workflows/compare/v1.54.1...v1.54.2) (2026-12-11)


### Bug Fixes

* **ci:** enforce pins for format/lint/mypy CI installs ([#5892](https://github.com/stranske/Workflows/issues/5892)) ([#5895](https://github.com/stranske/Workflows/issues/5895)) ([9a8baf3](https://github.com/stranske/Workflows/commit/9a8baf30308d4d2ef7dc836ff34124ca57a84476))

## [1.54.1](https://github.com/stranske/Workflows/compare/v1.54.0...v1.54.1) (2026-12-10)


### Bug Fixes

* **keepalive:** classify a spent Muse window as rate_limited ([#5886](https://github.com/stranske/Workflows/issues/5886)) ([eff7192](https://github.com/stranske/Workflows/commit/eff7192684a6f76334439979c6a420241c5d22db))

## [1.54.0](https://github.com/stranske/Workflows/compare/v1.53.1...v1.54.0) (2026-12-10)


### Features

* collect trip-planner[#2098](https://github.com/stranske/Workflows/issues/2098) post-merge evidence for [#5859](https://github.com/stranske/Workflows/issues/5859) ([#5877](https://github.com/stranske/Workflows/issues/5877)) ([58456ba](https://github.com/stranske/Workflows/commit/58456ba2c17e81ae1d18a8a0e086fc72dfaedb72))

## [1.53.1](https://github.com/stranske/Workflows/compare/v1.53.0...v1.53.1) (2026-12-10)


### Bug Fixes

* finish identity normalization and reader registry checks ([#5880](https://github.com/stranske/Workflows/issues/5880)) ([701f221](https://github.com/stranske/Workflows/commit/701f221cf1075d009d8da407c614ec35f764b7eb))

## [1.53.0](https://github.com/stranske/Workflows/compare/v1.52.37...v1.53.0) (2026-12-10)


### Features

* deliver experiment tick-1796852555-stranske-workflows-5852 ([#5860](https://github.com/stranske/Workflows/issues/5860)) ([bafaf0c](https://github.com/stranske/Workflows/commit/bafaf0cbc04b12681df370929408eed19d27407a))

## [1.52.37](https://github.com/stranske/Workflows/compare/v1.52.36...v1.52.37) (2026-12-09)


### Bug Fixes

* **sync:** skip overwriting trip-planner Python pins on generated delivery ([#5850](https://github.com/stranske/Workflows/issues/5850)) ([08dda16](https://github.com/stranske/Workflows/commit/08dda16088d7ccb13e8f6be627efa8cb314d84d2))

## [1.52.36](https://github.com/stranske/Workflows/compare/v1.52.35...v1.52.36) (2026-12-09)


### Bug Fixes

* **sync:** consumer lint-ruff N816/N806 on Deliverable-Render shipment paths ([#5820](https://github.com/stranske/Workflows/issues/5820)) ([85042b0](https://github.com/stranske/Workflows/commit/85042b0ebbcf6b7d9ab7f9c1987525f50ff05a74))

## [1.52.35](https://github.com/stranske/Workflows/compare/v1.52.34...v1.52.35) (2026-12-09)


### Bug Fixes

* **docs-drift:** scope apply_issues verification to batch docs under --all-docs ([#5835](https://github.com/stranske/Workflows/issues/5835)) ([1d5bbd8](https://github.com/stranske/Workflows/commit/1d5bbd84dfeb20332969b05f9c843bbeeb849faa))

## [1.52.34](https://github.com/stranske/Workflows/compare/v1.52.33...v1.52.34) (2026-12-09)


### Bug Fixes

* **sync:** resolve Ruff N816/N806 naming errors in synced Python sources ([#5814](https://github.com/stranske/Workflows/issues/5814)) ([#5819](https://github.com/stranske/Workflows/issues/5819)) ([ee72a0d](https://github.com/stranske/Workflows/commit/ee72a0d91d318786dce3908f104766a2f7928ccc))

## [1.52.33](https://github.com/stranske/Workflows/compare/v1.52.32...v1.52.33) (2026-12-08)


### Bug Fixes

* **pr-46:** read Gate run metadata with the job token ([#5799](https://github.com/stranske/Workflows/issues/5799)) ([820c60b](https://github.com/stranske/Workflows/commit/820c60b0484655109eb8aa9390f5d51fc90d25ed))

## [1.52.32](https://github.com/stranske/Workflows/compare/v1.52.31...v1.52.32) (2026-12-08)


### Bug Fixes

* **deps:** update non-major updates ([#5795](https://github.com/stranske/Workflows/issues/5795)) ([8bd74b7](https://github.com/stranske/Workflows/commit/8bd74b7222f044b030735a512a36a00f69163a1d))
* **tests:** sync faiss-cpu guard with requirements.txt ([#5796](https://github.com/stranske/Workflows/issues/5796)) ([#5797](https://github.com/stranske/Workflows/issues/5797)) ([902e153](https://github.com/stranske/Workflows/commit/902e153b3a438ae1afa521aabf641fd88fca7952))

## [1.52.31](https://github.com/stranske/Workflows/compare/v1.52.30...v1.52.31) (2026-12-07)


### Bug Fixes

* **tests:** weekly metrics Setup Node SHA pin survives dep bumps ([#5792](https://github.com/stranske/Workflows/issues/5792)) ([e8a8178](https://github.com/stranske/Workflows/commit/e8a81786289ad060c6cf06a2307f85b38a77f106))

## [1.52.30](https://github.com/stranske/Workflows/compare/v1.52.29...v1.52.30) (2026-12-07)


### Bug Fixes

* **deps:** update non-major updates ([#5783](https://github.com/stranske/Workflows/issues/5783)) ([9f72be9](https://github.com/stranske/Workflows/commit/9f72be95dfd41890a9c3029e0b3fe7697eb0a4b4))

## [1.52.29](https://github.com/stranske/Workflows/compare/v1.52.28...v1.52.29) (2026-12-06)


### Bug Fixes

* **pr-meta:** Refs preamble for goal-drift issues ([#5771](https://github.com/stranske/Workflows/issues/5771)) ([366c4c0](https://github.com/stranske/Workflows/commit/366c4c046665143c8f9b548e38a986ce367973be))

## [1.52.28](https://github.com/stranske/Workflows/compare/v1.52.27...v1.52.28) (2026-12-05)


### Bug Fixes

* finish stranske/Workflows[#5714](https://github.com/stranske/Workflows/issues/5714) (closer repair) ([#5728](https://github.com/stranske/Workflows/issues/5728)) ([f4df233](https://github.com/stranske/Workflows/commit/f4df23356abbdd067e6a6f716509af2222e0524c))
* finish stranske/Workflows[#5734](https://github.com/stranske/Workflows/issues/5734) (closer repair) ([#5737](https://github.com/stranske/Workflows/issues/5737)) ([95ea93d](https://github.com/stranske/Workflows/commit/95ea93dce6a27231e1e11a0f05be8822681cf8a2))
* **setup-api-client:** install declared minimatch from lock when absent ([#5733](https://github.com/stranske/Workflows/issues/5733)) ([34f86fb](https://github.com/stranske/Workflows/commit/34f86fb6fdc2423bec37ef5be7aafc9ae9062477))
* **sync:** clear trip-planner Black shipment failures ([#5743](https://github.com/stranske/Workflows/issues/5743)) ([#5744](https://github.com/stranske/Workflows/issues/5744)) ([47a8a89](https://github.com/stranske/Workflows/commit/47a8a89659695a0281f9beca207001ec532da4ee))

## [1.52.27](https://github.com/stranske/Workflows/compare/v1.52.26...v1.52.27) (2026-12-04)


### Bug Fixes

* **gate:** keep gate_summary multi-except 3.13-safe for consumer black ([#5717](https://github.com/stranske/Workflows/issues/5717)) ([095ad61](https://github.com/stranske/Workflows/commit/095ad61dc78f66fe4aedddfdadf3378e8a992354)), closes [#5716](https://github.com/stranske/Workflows/issues/5716)

## [1.52.26](https://github.com/stranske/Workflows/compare/v1.52.25...v1.52.26) (2026-12-04)


### Bug Fixes

* **sync:** format gate_summary for consumer Python 3.15 black ([#5714](https://github.com/stranske/Workflows/issues/5714)) ([#5715](https://github.com/stranske/Workflows/issues/5715)) ([fc93068](https://github.com/stranske/Workflows/commit/fc93068189f97ce4134b08ca5cb0bc74e6fbe4a3))

## [1.52.25](https://github.com/stranske/Workflows/compare/v1.52.24...v1.52.25) (2026-12-03)


### Bug Fixes

* **backplane:** registry no longer states a released owner hold ([#5633](https://github.com/stranske/Workflows/issues/5633)) ([f569a84](https://github.com/stranske/Workflows/commit/f569a847029fc0e6466b3407d096b6fc7c7ec879))
* **deps:** fix Renovate Python 3.15 cap and align verified action pins ([#5613](https://github.com/stranske/Workflows/issues/5613)) ([#5615](https://github.com/stranske/Workflows/issues/5615)) ([11ecbd8](https://github.com/stranske/Workflows/commit/11ecbd8fc4891c511e0e8ad3a8aec8900da69410))
* **deps:** update non-major updates ([#5612](https://github.com/stranske/Workflows/issues/5612)) ([743e672](https://github.com/stranske/Workflows/commit/743e67235488406331d225786ca593cb5d0e69fc))
* finish stranske/Workflows[#5665](https://github.com/stranske/Workflows/issues/5665) (closer repair) ([#5694](https://github.com/stranske/Workflows/issues/5694)) ([60d8cb3](https://github.com/stranske/Workflows/commit/60d8cb340d16fd8a9b0449b5b09304083128fd6d))
* **keepalive:** verification step skips agents the router has shed ([#5632](https://github.com/stranske/Workflows/issues/5632)) ([c794121](https://github.com/stranske/Workflows/commit/c7941210073e6d3959c1ae069d602eea64337dc7))
* **templates:** scope consumer workflow write permissions to jobs ([#5557](https://github.com/stranske/Workflows/issues/5557)) ([#5625](https://github.com/stranske/Workflows/issues/5625)) ([679833b](https://github.com/stranske/Workflows/commit/679833b81752b4142d22effc6064ac7af0f7ca4c))

## [1.52.24](https://github.com/stranske/Workflows/compare/v1.52.23...v1.52.24) (2026-11-29)


### Bug Fixes

* **workflows:** pin generated-delivery-seal to main SHA ([#5551](https://github.com/stranske/Workflows/issues/5551)) ([#5596](https://github.com/stranske/Workflows/issues/5596)) ([b98d0fc](https://github.com/stranske/Workflows/commit/b98d0fc11b9cf3c21ad6c43e48bbc69c9654dcb3))

## [1.52.23](https://github.com/stranske/Workflows/compare/v1.52.22...v1.52.23) (2026-11-29)


### Bug Fixes

* **tokens:** admit hosted keepalive sub-tasks to exclusive KEEPALIVE_APP pool ([#5582](https://github.com/stranske/Workflows/issues/5582)) ([6698844](https://github.com/stranske/Workflows/commit/669884499ed44c583e95d312a38d31c007b99263))

## [1.52.22](https://github.com/stranske/Workflows/compare/v1.52.21...v1.52.22) (2026-11-29)


### Bug Fixes

* **workflows:** remediate zizmor template-injection alerts ([#5552](https://github.com/stranske/Workflows/issues/5552)) ([8fbe406](https://github.com/stranske/Workflows/commit/8fbe4069d83f077a150c7a4ea3df83d89752644d))

## [1.52.21](https://github.com/stranske/Workflows/compare/v1.52.20...v1.52.21) (2026-11-28)


### Bug Fixes

* **health-85:** code-only ci-budget criteria and a one-window refile hold ([#5570](https://github.com/stranske/Workflows/issues/5570)) ([b5c95f9](https://github.com/stranske/Workflows/commit/b5c95f9770df4a85c0efd9c8bfd35a1f81b4096b))
* **tests:** call validate_template_sync from consumer_sync/ after [#5568](https://github.com/stranske/Workflows/issues/5568) ([#5572](https://github.com/stranske/Workflows/issues/5572)) ([f8e30b6](https://github.com/stranske/Workflows/commit/f8e30b6585014b56fc3acd416a743fcab32e2389))

## [1.52.20](https://github.com/stranske/Workflows/compare/v1.52.19...v1.52.20) (2026-11-28)


### Bug Fixes

* **deps:** align closer PyYAML floor, faiss-cpu, and Codex CLI 0.172.0 pins ([[#5354](https://github.com/stranske/Workflows/issues/5354)](https://github.com/stranske/Workflows/pull/5354)) ([f0f0244](https://github.com/stranske/Workflows/commit/f0f024421fbf3b39113129732bb3800a84d54fab))
* **deps:** exclude frozen trial Codex CLI pin from Renovate ([#5361](https://github.com/stranske/Workflows/issues/5361)) ([#5364](https://github.com/stranske/Workflows/issues/5364)) ([fa94238](https://github.com/stranske/Workflows/commit/fa94238197867bf5a012e7dee96a6bdf2106e024))
* stop Renovate bumping the pinned trial Codex CLI ([#5352](https://github.com/stranske/Workflows/issues/5352)) ([#5362](https://github.com/stranske/Workflows/issues/5362)) ([4c94915](https://github.com/stranske/Workflows/commit/4c949150767f94f87ed3dab9f719c9a70bfa18c2))
* **tokens:** isolate exclusive tokens from general API rotation ([#5414](https://github.com/stranske/Workflows/issues/5414)) ([c0f7463](https://github.com/stranske/Workflows/commit/c0f7463c46114407d2089e3705a97ada55a156bd))
* **trial:** isolate model profile trial on Codex CLI 0.153.2 lockfile ([[#5354](https://github.com/stranske/Workflows/issues/5354)](https://github.com/stranske/Workflows/pull/5354)) ([f0f0244](https://github.com/stranske/Workflows/commit/f0f024421fbf3b39113129732bb3800a84d54fab))

## [1.52.19](https://github.com/stranske/Workflows/compare/v1.52.18...v1.52.19) (2026-11-27)


### Bug Fixes

* **verifier:** capture bounded shell exit status artifacts ([#5351](https://github.com/stranske/Workflows/issues/5351)) ([dec4d30](https://github.com/stranske/Workflows/commit/dec4d30fc783a29cd5665a5481984205ebcc45b6))

## [1.52.18](https://github.com/stranske/Workflows/compare/v1.52.17...v1.52.18) (2026-11-27)


### Bug Fixes

* distinguish Health 78 trackers from design issues ([#5338](https://github.com/stranske/Workflows/issues/5338)) ([dea846b](https://github.com/stranske/Workflows/commit/dea846b8d81a2eda5101db651bdaa45cd2cd5c99))
* mark maintenance PR publishers as automation ([#5299](https://github.com/stranske/Workflows/issues/5299)) ([ce64a90](https://github.com/stranske/Workflows/commit/ce64a90124d2ab1b471895350bd902eb01afe0a2))

## [1.52.17](https://github.com/stranske/Workflows/compare/v1.52.16...v1.52.17) (2026-11-26)


### Bug Fixes

* **ci:** surface JUnit test failures and coverage shortfalls in Finalize check results ([#5275](https://github.com/stranske/Workflows/issues/5275)) ([ab57c17](https://github.com/stranske/Workflows/commit/ab57c177d9699da886f3a1beb64130af659cbb37))

## [1.52.16](https://github.com/stranske/Workflows/compare/v1.52.15...v1.52.16) (2026-11-26)


### Bug Fixes

* **sync:** wake a held fleet campaign after review clears ([#5270](https://github.com/stranske/Workflows/issues/5270)) ([eda9c15](https://github.com/stranske/Workflows/commit/eda9c15ef028899eba06fa707adac2ea4a86d897))

## [1.52.15](https://github.com/stranske/Workflows/compare/v1.52.14...v1.52.15) (2026-11-26)


### Bug Fixes

* **belt:** initialize dispatcher API client before resolving Workflows ref ([#5261](https://github.com/stranske/Workflows/issues/5261)) ([16b7e80](https://github.com/stranske/Workflows/commit/16b7e8076ad90811b72267bc858b6a7bbcc4e526))
* **keepalive:** stop Codex from publishing to closed PRs ([#5260](https://github.com/stranske/Workflows/issues/5260)) ([18540f8](https://github.com/stranske/Workflows/commit/18540f8f763d0125b6e3b2205415045ec03b0ffc))

## [1.52.14](https://github.com/stranske/Workflows/compare/v1.52.13...v1.52.14) (2026-11-26)


### Bug Fixes

* **health85:** stop publishing evidence for a closed delivery issue ([#5256](https://github.com/stranske/Workflows/issues/5256)) ([e5d706d](https://github.com/stranske/Workflows/commit/e5d706d5ae900abeb4def305125c06713a718dbc))

## [1.52.13](https://github.com/stranske/Workflows/compare/v1.52.12...v1.52.13) (2026-11-26)


### Bug Fixes

* **keepalive:** skip pulls that have already closed ([#5250](https://github.com/stranske/Workflows/issues/5250)) ([d3e1ac6](https://github.com/stranske/Workflows/commit/d3e1ac67ec2c4e0e28ce1b456995da49c0f221f4))

## [1.52.12](https://github.com/stranske/Workflows/compare/v1.52.11...v1.52.12) (2026-11-26)


### Bug Fixes

* bind consumer drift coverage to the current sync plan ([#5245](https://github.com/stranske/Workflows/issues/5245)) ([2cdcb6b](https://github.com/stranske/Workflows/commit/2cdcb6b3e7829eeb2f92acea3016007b6ef24a44))

## [1.52.11](https://github.com/stranske/Workflows/compare/v1.52.10...v1.52.11) (2026-11-26)


### Bug Fixes

* **optimizer:** preserve valid Apply provider text blocks ([#5226](https://github.com/stranske/Workflows/issues/5226)) ([1d52b32](https://github.com/stranske/Workflows/commit/1d52b323182f458edf4228c1b14719164b8a3e52))

## [1.52.10](https://github.com/stranske/Workflows/compare/v1.52.9...v1.52.10) (2026-11-26)


### Bug Fixes

* report the required Gate Python runtime results ([#5213](https://github.com/stranske/Workflows/issues/5213)) ([b2504db](https://github.com/stranske/Workflows/commit/b2504db5c790b675fe84acbed622900736601560))

## [1.52.9](https://github.com/stranske/Workflows/compare/v1.52.8...v1.52.9) (2026-11-26)


### Bug Fixes

* bind Gate comments to the authored attempt ([#5206](https://github.com/stranske/Workflows/issues/5206)) ([4eaf777](https://github.com/stranske/Workflows/commit/4eaf777d7b41f34f2c15184eb2f5f0982e6bd5b3))

## [1.52.8](https://github.com/stranske/Workflows/compare/v1.52.7...v1.52.8) (2026-11-26)


### Bug Fixes

* preserve repair classification markers in pytest JUnit ([#5204](https://github.com/stranske/Workflows/issues/5204)) ([bfd78db](https://github.com/stranske/Workflows/commit/bfd78dbd4d584fdcba4f01fcee8d6366ba3869cc))

## [1.52.7](https://github.com/stranske/Workflows/compare/v1.52.6...v1.52.7) (2026-11-26)


### Bug Fixes

* respect tracing opt-out in raw consumer provider template ([#5198](https://github.com/stranske/Workflows/issues/5198)) ([3219a41](https://github.com/stranske/Workflows/commit/3219a41f47196ebf32898b873c001f53d3684ee9))

## [1.52.6](https://github.com/stranske/Workflows/compare/v1.52.5...v1.52.6) (2026-11-25)


### Bug Fixes

* reject non-benchmark input in Maint 86 ([#5192](https://github.com/stranske/Workflows/issues/5192)) ([8c498fe](https://github.com/stranske/Workflows/commit/8c498fea5a86171d511fd99cc32a119b6316a755))

## [1.52.5](https://github.com/stranske/Workflows/compare/v1.52.4...v1.52.5) (2026-11-25)


### Bug Fixes

* route protected Maint 72 cleanup through review ([#5187](https://github.com/stranske/Workflows/issues/5187)) ([d9d1b7b](https://github.com/stranske/Workflows/commit/d9d1b7b6bddefc8b30d3f3deaa0beeca2946a5e4))

## [1.52.4](https://github.com/stranske/Workflows/compare/v1.52.3...v1.52.4) (2026-11-25)


### Bug Fixes

* finish stranske/Workflows[#5161](https://github.com/stranske/Workflows/issues/5161) (closer repair) ([#5183](https://github.com/stranske/Workflows/issues/5183)) ([59c9e10](https://github.com/stranske/Workflows/commit/59c9e103ea6a680ebf7c9fcf803cfe95b279cf67))

## [1.52.3](https://github.com/stranske/Workflows/compare/v1.52.2...v1.52.3) (2026-11-22)


### Bug Fixes

* **health-67:** skip drift issue creation on pull_request runs ([#4980](https://github.com/stranske/Workflows/issues/4980)) ([77de66e](https://github.com/stranske/Workflows/commit/77de66ef82573273c95eb4f44efff1ca3ec67527))

## [1.52.2](https://github.com/stranske/Workflows/compare/v1.52.1...v1.52.2) (2026-11-22)


### Bug Fixes

* finish stranske/Workflows[#4770](https://github.com/stranske/Workflows/issues/4770) (closer repair) ([#4940](https://github.com/stranske/Workflows/issues/4940)) ([5af97e3](https://github.com/stranske/Workflows/commit/5af97e326c046304a2bba08b3b6df1cdb6fa3c7e))

## [1.52.1](https://github.com/stranske/Workflows/compare/v1.52.0...v1.52.1) (2026-11-19)


### Bug Fixes

* **sync-campaign:** an acknowledgment older than the intent's observation does not count ([#4743](https://github.com/stranske/Workflows/issues/4743)) ([ff39150](https://github.com/stranske/Workflows/commit/ff391504f4e97ad58ed73a898831bbd2fb98331d))

## [1.52.0](https://github.com/stranske/Workflows/compare/v1.51.1...v1.52.0) (2026-11-18)


### Features

* **keepalive:** run the repo's own checks before every push; keep deliveries to code and tests ([#4736](https://github.com/stranske/Workflows/issues/4736)) ([7bba51c](https://github.com/stranske/Workflows/commit/7bba51c1a8a9b91458005c08b790a3c056a91349))
* **model-table:** Gemini 4 Hydrogen replaces 3.8 Flash for cheap/mid ([#4694](https://github.com/stranske/Workflows/issues/4694)) ([60fb12d](https://github.com/stranske/Workflows/commit/60fb12df206c08bba83043ac08813ad7f92cfaed))
* **runner:** record requested and reported model in completion receipts ([#4693](https://github.com/stranske/Workflows/issues/4693)) ([04851b7](https://github.com/stranske/Workflows/commit/04851b77c089cdfcbbad84a7e190edd8cb70ebdb))


### Bug Fixes

* **codex-run:** name the configured model on a receipt when the run stops before the CLI ([#4722](https://github.com/stranske/Workflows/issues/4722)) ([4d8e7a6](https://github.com/stranske/Workflows/commit/4d8e7a69e3ef3648524b17f9eb71b378c1f9aae0))
* **gate:** a failed runtime-AC label write fails Gate (root and consumer template) ([#4724](https://github.com/stranske/Workflows/issues/4724)) ([f0d2647](https://github.com/stranske/Workflows/commit/f0d264772cacf405cfddff47442cae9028902734))
* **gate:** label deliberate-break PRs from a dedicated job that can write PR labels ([#4688](https://github.com/stranske/Workflows/issues/4688)) ([9604756](https://github.com/stranske/Workflows/commit/9604756e09a3559a86bea79ebaffe9ea728e804b))
* **health-41:** verify branch rules against required-contexts.json ([#4727](https://github.com/stranske/Workflows/issues/4727)) ([9878ef1](https://github.com/stranske/Workflows/commit/9878ef15f7270458104348128ca820aec2b01ae8))
* **keepalive:** preserve current gate citations on status refresh ([#4692](https://github.com/stranske/Workflows/issues/4692)) ([d465c48](https://github.com/stranske/Workflows/commit/d465c4833b0820d64693e03351c1df763fb531ed))
* **maint-46:** keep context.repo when the tracker swaps in the Gate run ([#4725](https://github.com/stranske/Workflows/issues/4725)) ([fb9e59b](https://github.com/stranske/Workflows/commit/fb9e59b2ac9127b758869c71633d38c1ea03f9b2))
* **maint-66:** drop jq -s on single runs array for monthly audit stats ([#4708](https://github.com/stranske/Workflows/issues/4708)) ([47c71e7](https://github.com/stranske/Workflows/commit/47c71e7ec9548ffd1a463bdbebe00d2d9be05553))
* **tests:** format test_maint76_claude_review_dispatch for Gate lint-format ([#4740](https://github.com/stranske/Workflows/issues/4740)) ([68dfcca](https://github.com/stranske/Workflows/commit/68dfccae06410a7ccc0cc428756a5d890770e1a9))

## [1.51.1](https://github.com/stranske/Workflows/compare/v1.51.0...v1.51.1) (2026-11-12)


### Bug Fixes

* automate genuine Health85 evidence reconciliation ([#4625](https://github.com/stranske/Workflows/issues/4625)) ([abf69b9](https://github.com/stranske/Workflows/commit/abf69b9dfb2bf4df35b5024723a6e8ab1199e6ae))
* **gate:** bound github scripts tests so a hung file fails fast and is named ([#4640](https://github.com/stranske/Workflows/issues/4640)) ([4567545](https://github.com/stranske/Workflows/commit/4567545f5622c8cb11668609ccff32c23182ad1d))
* **gemini:** install the agy release binary whatever the archive names it ([#4673](https://github.com/stranske/Workflows/issues/4673)) ([650ccf6](https://github.com/stranske/Workflows/commit/650ccf6d98a25b8a17a1e031880e4091f65b9843))
* **intake:** name why the route-weights export was not used ([#4653](https://github.com/stranske/Workflows/issues/4653)) ([6ca5800](https://github.com/stranske/Workflows/commit/6ca5800a9545f5caf15d2700c844dbe87763ffdc))
* **keepalive:** never stage CLI tool state from the workspace ([#4675](https://github.com/stranske/Workflows/issues/4675)) ([5af2003](https://github.com/stranske/Workflows/commit/5af20039976a243026bb0ace2240355efcac4bce))
* **langsmith:** migrate deprecated reads to SmithDB v2 ([#4670](https://github.com/stranske/Workflows/issues/4670)) ([35df199](https://github.com/stranske/Workflows/commit/35df199b9e3897efba573a3538349a61c7e2a083))
* **maint-71:** account for historical dev-tool candidates and record delivery evidence ([#4629](https://github.com/stranske/Workflows/issues/4629)) ([e0cff78](https://github.com/stranske/Workflows/commit/e0cff78a8537be83e296761536fbda3038b4ca2d))
* **maint-71:** carry campaign no-change evidence to a newer head that touched no plan-managed path ([#4639](https://github.com/stranske/Workflows/issues/4639)) ([c1f27d8](https://github.com/stranske/Workflows/commit/c1f27d82180b10b7213aea099f8feec30c3e15b1))
* **maint-79:** wait for required checks to report before reading them as failed ([#4622](https://github.com/stranske/Workflows/issues/4622)) ([da7ff94](https://github.com/stranske/Workflows/commit/da7ff9471106c47436f9b1ddceaec99fbf0a75e0))
* **maint-82:** re-plan a checks_failed handoff whose checks recover on the same head ([#4638](https://github.com/stranske/Workflows/issues/4638)) ([aaa62c5](https://github.com/stranske/Workflows/commit/aaa62c5a717730c4032f145983d22d4551a74e14)), closes [#4636](https://github.com/stranske/Workflows/issues/4636)
* **maint-82:** re-plan a recovered checks_failed handoff when the PR is unstable ([#4644](https://github.com/stranske/Workflows/issues/4644)) ([34e004a](https://github.com/stranske/Workflows/commit/34e004a3b4f4cc51a76460784d09991ba09d6366))
* **maint-82:** wake the campaign commit once a plan's candidates are prepared and its deliveries are done ([#4645](https://github.com/stranske/Workflows/issues/4645)) ([7d68562](https://github.com/stranske/Workflows/commit/7d6856222f6df10a91a113a464f2741e0b82702d))
* require published Health 85 evidence for issue 4619 ([#4634](https://github.com/stranske/Workflows/issues/4634)) ([e47d7a0](https://github.com/stranske/Workflows/commit/e47d7a0f0f15c212f2ab0afe7a3eb36e09538555))
* **verifier:** complete retained-artifact classifier and collector evidence ([#4628](https://github.com/stranske/Workflows/issues/4628)) ([e991954](https://github.com/stranske/Workflows/commit/e99195408b0d916c14c2c2f34a4b7a0a91ef8fb9))


### Performance Improvements

* **ci:** guard large template parity assertions against difflib stalls ([#4620](https://github.com/stranske/Workflows/issues/4620)) ([a54f412](https://github.com/stranske/Workflows/commit/a54f412a4aea3a49241b502abf415bf769e08dea))
* **ci:** reduce synthetic pytest subprocess startup in Gate ([#4647](https://github.com/stranske/Workflows/issues/4647)) ([40a103f](https://github.com/stranske/Workflows/commit/40a103f20968e85cba79a12ac5cebf1b7731e1dc))

## [1.51.0](https://github.com/stranske/Workflows/compare/v1.50.1...v1.51.0) (2026-11-10)


### Features

* **agents:** one shared model table for hosted and local agent runs ([#4545](https://github.com/stranske/Workflows/issues/4545)) ([0ef7abc](https://github.com/stranske/Workflows/commit/0ef7abc328dcae737392dc6b0c04d9e431727b55))
* **issues:** shared validate-and-rewrite loop; format guard counts real attempts, hands give-ups to the opener lane ([#4442](https://github.com/stranske/Workflows/issues/4442)) ([ff86eb8](https://github.com/stranske/Workflows/commit/ff86eb8d4ee151a039f386e98e24f6ee9483be16))
* **route-weights:** follow comparative_rank when export sets comparative.route_enabled ([#4617](https://github.com/stranske/Workflows/issues/4617)) ([de6bb95](https://github.com/stranske/Workflows/commit/de6bb951a340bc7b0125224f88ff19193f4dc741))


### Bug Fixes

* **agents:** hosted Gemini runs the fleet's models, trusts its workspace, and tracks CLI releases ([#4576](https://github.com/stranske/Workflows/issues/4576)) ([122b67e](https://github.com/stranske/Workflows/commit/122b67ebdb72488696c972d1daa1cfdf73d6e3e8))
* **alerts:** close a producer's failure alert when a later run succeeds ([#4592](https://github.com/stranske/Workflows/issues/4592)) ([8a46792](https://github.com/stranske/Workflows/commit/8a46792f5e22b4936744161a8ac01fbadcc6c60a))
* align synced LLM tool types with consumer mypy ([#4410](https://github.com/stranske/Workflows/issues/4410)) ([62672b6](https://github.com/stranske/Workflows/commit/62672b61b18b16d6301e5e671dfe43e5fd9f1d15))
* **auto-pilot:** bound the format-pause wakeup retry loop ([#4563](https://github.com/stranske/Workflows/issues/4563)) ([9740d0b](https://github.com/stranske/Workflows/commit/9740d0b9d5993379a3bd976dfd624c066bd2dac3))
* **auto-pilot:** retry comment counts include the retry it records ([#4610](https://github.com/stranske/Workflows/issues/4610)) ([3c1e255](https://github.com/stranske/Workflows/commit/3c1e25585532364396a31e494b7a470228e14142))
* **autofix:** require an observed PR head before completion ([#4601](https://github.com/stranske/Workflows/issues/4601)) ([55f67f4](https://github.com/stranske/Workflows/commit/55f67f4120592494e32e77e19142d4242db0f496))
* **automerge:** use PR task completion instead of stale source boxes ([#4441](https://github.com/stranske/Workflows/issues/4441)) ([cb380fb](https://github.com/stranske/Workflows/commit/cb380fbef7618e173d5fb61967b273a5904b6a6e))
* **autopilot:** reject no-op label runs as verifier evidence ([#4537](https://github.com/stranske/Workflows/issues/4537)) ([c2ac6f3](https://github.com/stranske/Workflows/commit/c2ac6f38d6f2ce73f000158fa6f729bfece82092))
* **autopilot:** require PR-bound verification before guarded completion ([#4463](https://github.com/stranske/Workflows/issues/4463)) ([7ab99d0](https://github.com/stranske/Workflows/commit/7ab99d09429a3b35aa55f7744f8c75b467f42536))
* **backplane:** refresh expired registry rechecks ([#4440](https://github.com/stranske/Workflows/issues/4440)) ([c2dc847](https://github.com/stranske/Workflows/commit/c2dc84733a016e34939a49cd9b9cc70c128b9c3b))
* bind public-capture contributor checks to case repository ([#4412](https://github.com/stranske/Workflows/issues/4412)) ([6cf49cb](https://github.com/stranske/Workflows/commit/6cf49cb29e356e1f400849dea36521c9647a2894))
* **ci_history:** do not re-annotate record in the missing-file branch ([#4509](https://github.com/stranske/Workflows/issues/4509)) ([37e2300](https://github.com/stranske/Workflows/commit/37e230009cdba04743376410c9f72356b85fb64f))
* finish stranske/Workflows[#4005](https://github.com/stranske/Workflows/issues/4005) (closer repair) ([#4403](https://github.com/stranske/Workflows/issues/4403)) ([8e25712](https://github.com/stranske/Workflows/commit/8e25712fa034141518ef45f4e5a22debfe500407))
* finish stranske/Workflows[#4019](https://github.com/stranske/Workflows/issues/4019) (closer repair) ([#4406](https://github.com/stranske/Workflows/issues/4406)) ([2bd1aa0](https://github.com/stranske/Workflows/commit/2bd1aa094698d3e9f2ce91f754f6b00fb748a52d))
* finish stranske/Workflows[#4170](https://github.com/stranske/Workflows/issues/4170) (closer repair) ([#4465](https://github.com/stranske/Workflows/issues/4465)) ([5af5347](https://github.com/stranske/Workflows/commit/5af534766f3706b109eac5b163b74ff968eef74a))
* finish stranske/Workflows[#4364](https://github.com/stranske/Workflows/issues/4364) (closer repair) ([81e575a](https://github.com/stranske/Workflows/commit/81e575a008db219b8b63761014025d182d095128))
* finish stranske/Workflows[#4366](https://github.com/stranske/Workflows/issues/4366) (closer repair) ([#4450](https://github.com/stranske/Workflows/issues/4450)) ([f2849e4](https://github.com/stranske/Workflows/commit/f2849e4ac5c30e8dd43bf5aafe4591e0aeb2bd9c))
* finish stranske/Workflows[#4368](https://github.com/stranske/Workflows/issues/4368) (closer repair) ([#4445](https://github.com/stranske/Workflows/issues/4445)) ([f4992ef](https://github.com/stranske/Workflows/commit/f4992effac915a574241039b4b9b254d3162cbda))
* finish stranske/Workflows[#4369](https://github.com/stranske/Workflows/issues/4369) (closer repair) ([d77a8e3](https://github.com/stranske/Workflows/commit/d77a8e3ad93aaf4339fff0180bafa1264e3ec7c0))
* finish stranske/Workflows[#4369](https://github.com/stranske/Workflows/issues/4369) (closer repair) ([#4546](https://github.com/stranske/Workflows/issues/4546)) ([e0d934e](https://github.com/stranske/Workflows/commit/e0d934ed66a3f131726e9145574464c464ab08f1))
* finish stranske/Workflows[#4462](https://github.com/stranske/Workflows/issues/4462) (closer repair) ([4713527](https://github.com/stranske/Workflows/commit/47135272d5424fac8ec61ae2a3197528c427d1ea))
* finish stranske/Workflows[#4555](https://github.com/stranske/Workflows/issues/4555) (closer repair) ([#4573](https://github.com/stranske/Workflows/issues/4573)) ([fc55a53](https://github.com/stranske/Workflows/commit/fc55a53da93e8abca14f1e5e2202e9b469865436))
* finish stranske/Workflows[#4615](https://github.com/stranske/Workflows/issues/4615) (closer repair) ([#4621](https://github.com/stranske/Workflows/issues/4621)) ([e0ce646](https://github.com/stranske/Workflows/commit/e0ce646599ecc6f95a604b7ce204d588b62f3754))
* **formatter:** accept provider text content blocks ([#4438](https://github.com/stranske/Workflows/issues/4438)) ([bdda6d0](https://github.com/stranske/Workflows/commit/bdda6d0fbfea27fde3dd3ea56c34556c11ad3e82))
* **gate:** skip fork status publication on same-repo runs and missing open PRs ([#4596](https://github.com/stranske/Workflows/issues/4596)) ([94fd047](https://github.com/stranske/Workflows/commit/94fd0470b88d608a7fca67517abf67dd8fbbcb04))
* **guarded-merge:** publish guarded merge failure receipt and log credential source ([#4480](https://github.com/stranske/Workflows/issues/4480)) ([ebda98f](https://github.com/stranske/Workflows/commit/ebda98f8e3cdb3d8c9f91718c2dfb921a7961604))
* **maint68:** a verified no-op keeps the existing head's source identity ([#4469](https://github.com/stranske/Workflows/issues/4469)) ([13f3943](https://github.com/stranske/Workflows/commit/13f3943cbab14058f5c3456efe5e160382b44808))
* **maint71:** a canary with no candidate PR requests a full canary run instead of failing ([#4553](https://github.com/stranske/Workflows/issues/4553)) ([1a7a3c7](https://github.com/stranske/Workflows/commit/1a7a3c7de40b62af2839cb138e8d2abfe72fc766))
* **maint71:** a cancelled refresh that never started does not hold the next one ([#4552](https://github.com/stranske/Workflows/issues/4552)) ([bbfc6ae](https://github.com/stranske/Workflows/commit/bbfc6ae604c8e8c4021138c5efe964a368482957))
* **maint71:** count the unanswered window from the first request on the thread ([#4498](https://github.com/stranske/Workflows/issues/4498)) ([0b49ae8](https://github.com/stranske/Workflows/commit/0b49ae80779d9c818a4916761a8e940c8d327f9d))
* **maint71:** drain review findings whose originating reviewer stays silent ([#4490](https://github.com/stranske/Workflows/issues/4490)) ([c13984a](https://github.com/stranske/Workflows/commit/c13984afb0cfb701d3acc3a649406a4057f4043c))
* **maint71:** keep reassessment requests out of the stable-PR writer queue ([#4496](https://github.com/stranske/Workflows/issues/4496)) ([e4bfc36](https://github.com/stranske/Workflows/commit/e4bfc366def4ae4c3e13e6b4c04b2336f017e873))
* **maint71:** re-pin the campaign handoff to an accepted canary refresh ([#4467](https://github.com/stranske/Workflows/issues/4467)) ([f82deb3](https://github.com/stranske/Workflows/commit/f82deb3e0f00f1f9934bbe3b91ab212b6fed1199))
* measure verifier phases directly and retain original 3.12 evidence ([cf482ea](https://github.com/stranske/Workflows/commit/cf482ea5ef97b2a3eaf01727270b5d3be33022a1))
* **pins:** propose dev-tool updates with the Workflows App token, not only OWNER_PR_PAT ([#4479](https://github.com/stranske/Workflows/issues/4479)) ([6f9c72e](https://github.com/stranske/Workflows/commit/6f9c72e17bbefd3f29ed35e2dda8ef01df8fd86a))
* prevent Cursor orphan PRs after target closure ([#4564](https://github.com/stranske/Workflows/issues/4564)) ([751ae46](https://github.com/stranske/Workflows/commit/751ae468124719e77847a139854bd7858a777a24))
* probe actual coverage report boundaries inside the execution loop ([43fc63f](https://github.com/stranske/Workflows/commit/43fc63febb0522b610a78f9dcac3e3c610937727))
* restore scoped rate-limit cleanup and prove HTTPError closure ([#4395](https://github.com/stranske/Workflows/issues/4395)) ([3e513d3](https://github.com/stranske/Workflows/commit/3e513d30e1b11b30bd6a2fdc224adbca97d85930))
* sync tool versions to resolve integration-tests drift ([#4574](https://github.com/stranske/Workflows/issues/4574)) ([e8f9b47](https://github.com/stranske/Workflows/commit/e8f9b47a39fbdedd8093446070fcc1fa30930c09))
* **sync-findings:** keep slot override positions and survive a concurrent label create ([#4474](https://github.com/stranske/Workflows/issues/4474)) ([d52cf72](https://github.com/stranske/Workflows/commit/d52cf721226d692364b97db529fafda6a869390b))
* **sync:** cache verified terminal receipts and compact refresh reports ([#4603](https://github.com/stranske/Workflows/issues/4603)) ([63b723d](https://github.com/stranske/Workflows/commit/63b723d27039df3912a0cd7c8feb2ad223a2fc22))
* **sync:** preserve campaign identity in full-scope refresh ([#4439](https://github.com/stranske/Workflows/issues/4439)) ([7862c73](https://github.com/stranske/Workflows/commit/7862c733f817353d3c1a9d0abb9e81d28bcfc4d0))
* **sync:** preserve conversation policy, durable acknowledgments and frozen refresh source ([#4544](https://github.com/stranske/Workflows/issues/4544)) ([239380b](https://github.com/stranske/Workflows/commit/239380b8275af79ab05820117183c3fb136bd3b6))
* **sync:** reconcile legacy history without replacing current deliveries ([#4614](https://github.com/stranske/Workflows/issues/4614)) ([66c5804](https://github.com/stranske/Workflows/commit/66c580490820ec5b645f3230ea5655dd1db48bed))
* **sync:** reconcile refreshed dev-tool heads from durable queue ([#4547](https://github.com/stranske/Workflows/issues/4547)) ([e9516d1](https://github.com/stranske/Workflows/commit/e9516d152196e29110c8f581cc942b91aa708cf9))
* **sync:** recover Maint 71 PR inventory through GraphQL ([#4536](https://github.com/stranske/Workflows/issues/4536)) ([a7715eb](https://github.com/stranske/Workflows/commit/a7715eb49cb44d1e21e6b0488d6f8b8a5c567a7c))
* **sync:** recover original canceled jobless Agents Guard events ([#4616](https://github.com/stranske/Workflows/issues/4616)) ([9dcc645](https://github.com/stranske/Workflows/commit/9dcc645ba2b51f6db655486cec7e06e1f7d5e5b4))
* **sync:** suppress duplicate multiline continuation dispatches ([#4540](https://github.com/stranske/Workflows/issues/4540)) ([cff9bcc](https://github.com/stranske/Workflows/commit/cff9bcc8c49a52bc1e231d15f0a9a1c7800c0e1d))
* **verifier:** preserve truthful bounded evaluation failure receipts ([#4214](https://github.com/stranske/Workflows/issues/4214)) ([b415f5e](https://github.com/stranske/Workflows/commit/b415f5e50626fb9cc89cc1e4300b1e87671ac7d2))

## [1.50.1](https://github.com/stranske/Workflows/compare/v1.50.0...v1.50.1) (2026-10-31)


### Bug Fixes

* **verifier:** reconcile resumed corpus judge selection ([#4350](https://github.com/stranske/Workflows/issues/4350)) ([e547ece](https://github.com/stranske/Workflows/commit/e547eceac632b23cba8c1b75118127493051c3a2))

## [1.50.0](https://github.com/stranske/Workflows/compare/v1.49.0...v1.50.0) (2026-10-31)


### Features

* **verifier:** retire automatic judge approval; stop the daily shadow report while off ([#4354](https://github.com/stranske/Workflows/issues/4354)) ([9599d93](https://github.com/stranske/Workflows/commit/9599d93f2917ec5de9e54c9193638eb5f689a79d))
* **verifier:** slot-3 capacity backup when one judge's budget is exhausted ([#4357](https://github.com/stranske/Workflows/issues/4357)) ([a2ffedd](https://github.com/stranske/Workflows/commit/a2ffeddfa217b838d4fbd0cea840a81cf98406d1))
* **verifier:** trial Gemini and Mistral (Vibe) as slot-3 capacity-backup candidates ([#4356](https://github.com/stranske/Workflows/issues/4356)) ([306fc9e](https://github.com/stranske/Workflows/commit/306fc9e79d891030395211fdae8ae1387f2b37c3))


### Bug Fixes

* **maint71:** rerun a cancelled newest canary Gate instead of holding promotion ([#4351](https://github.com/stranske/Workflows/issues/4351)) ([81e6e39](https://github.com/stranske/Workflows/commit/81e6e39188c666cffc5814cbfedf90d3138735d5))
* **screen:** bind contributor-tier eligibility to the actual prompt inputs ([#4107](https://github.com/stranske/Workflows/issues/4107)) ([#4355](https://github.com/stranske/Workflows/issues/4355)) ([77e239f](https://github.com/stranske/Workflows/commit/77e239ff955f242937d5d90e04ac38085256fcaf))
* **sync:** anchor integration API setup to the workspace ([#4345](https://github.com/stranske/Workflows/issues/4345)) ([0adc328](https://github.com/stranske/Workflows/commit/0adc328d681922abcd0b0523948387e8998ac257))
* **sync:** keep Orchestrator's sharded gate_summary.py local ([#4353](https://github.com/stranske/Workflows/issues/4353)) ([861a1cf](https://github.com/stranske/Workflows/commit/861a1cfc53c75d521d27e9a9ce86e290c4f23b6f))
* **sync:** separate delivery checkout; deliver setup-api-client action to WIT ([#4347](https://github.com/stranske/Workflows/issues/4347)) ([aeb85d0](https://github.com/stranske/Workflows/commit/aeb85d02a915030dc0ac35410ae22a038022ddd6))

## [1.49.0](https://github.com/stranske/Workflows/compare/v1.48.0...v1.49.0) (2026-10-30)


### Features

* **verifier:** gpt-6.1-sol in production; daily shadow off; session-adjudicated trials ([#4342](https://github.com/stranske/Workflows/issues/4342)) ([bed203e](https://github.com/stranske/Workflows/commit/bed203e1c9c83b1669e077983d52dc776e9a22a4))


### Bug Fixes

* **integration-template:** omit synced tooling from coverage scope ([#4338](https://github.com/stranske/Workflows/issues/4338)) ([#4340](https://github.com/stranske/Workflows/issues/4340)) ([1421b73](https://github.com/stranske/Workflows/commit/1421b73faee5b29e13531a67b3afd831fce8eb8e))
* **sync:** deliver manifest hub scripts and removals to Workflows-Integration-Tests ([#4341](https://github.com/stranske/Workflows/issues/4341)) ([13957f9](https://github.com/stranske/Workflows/commit/13957f9653ec8d5892612bfafec198738a0a1df0))

## [1.48.0](https://github.com/stranske/Workflows/compare/v1.47.2...v1.48.0) (2026-10-30)


### Features

* **verifier-shadow:** finish Cursor, add Muse Wonder and a terra effort check ([#4335](https://github.com/stranske/Workflows/issues/4335)) ([c0019ca](https://github.com/stranske/Workflows/commit/c0019ca374dc071a196c4424324088dd4ff9f142))


### Bug Fixes

* **integration-template:** sparse-checkout the retry helper's sibling modules ([#4336](https://github.com/stranske/Workflows/issues/4336)) ([9004902](https://github.com/stranske/Workflows/commit/90049023f4f600fb0ccd6ceaefaf74ce80c25c15))

## [1.47.2](https://github.com/stranske/Workflows/compare/v1.47.1...v1.47.2) (2026-10-29)


### Bug Fixes

* **verifier:** normalize typed summary transport ([#4333](https://github.com/stranske/Workflows/issues/4333)) ([2127a7d](https://github.com/stranske/Workflows/commit/2127a7d8a840f8b3cc877cc879fdbcbdc572aac9))

## [1.47.1](https://github.com/stranske/Workflows/compare/v1.47.0...v1.47.1) (2026-10-29)


### Bug Fixes

* **verifier-shadow:** rate a result only when a model answered ([#4331](https://github.com/stranske/Workflows/issues/4331)) ([a299b19](https://github.com/stranske/Workflows/commit/a299b19bb5ecbf1e095d7d830ff324fe61a75c05))

## [1.47.0](https://github.com/stranske/Workflows/compare/v1.46.1...v1.47.0) (2026-10-29)


### Features

* **verifier-shadow:** run every judge on the labelled corpus at once ([#4329](https://github.com/stranske/Workflows/issues/4329)) ([46dd42f](https://github.com/stranske/Workflows/commit/46dd42f170834b44d56f73f3e2220d414529a71c))
* **verifier:** move the production OpenAI judge to gpt-6.1-terra ([#4328](https://github.com/stranske/Workflows/issues/4328)) ([beacdd9](https://github.com/stranske/Workflows/commit/beacdd960d565946d0e545c0b8bdb3de8833c93f))


### Bug Fixes

* **integration-template:** pass only ACTIONS_BOT_PAT to setup-api-client ([#4327](https://github.com/stranske/Workflows/issues/4327)) ([f9d3cd9](https://github.com/stranske/Workflows/commit/f9d3cd99f8da7ba848f15f1bd49d8d40d5893059))

## [1.46.1](https://github.com/stranske/Workflows/compare/v1.46.0...v1.46.1) (2026-10-29)


### Bug Fixes

* integration template no longer reads secrets in step conditions ([#4326](https://github.com/stranske/Workflows/issues/4326)) ([6fd569f](https://github.com/stranske/Workflows/commit/6fd569f9ebebed1c1116793545edb0e32753c0e9))
* **verifier-shadow:** wait only for external candidates before adjudicating ([#4323](https://github.com/stranske/Workflows/issues/4323)) ([7924dbb](https://github.com/stranske/Workflows/commit/7924dbbbe59eb30be53c3928dd0eb0b5a0d2bd3a))

## [1.46.0](https://github.com/stranske/Workflows/compare/v1.45.0...v1.46.0) (2026-10-29)


### Features

* **verifier-shadow:** grade candidates by blind-adjudicated work, not verdict agreement ([#4317](https://github.com/stranske/Workflows/issues/4317)) ([5d26068](https://github.com/stranske/Workflows/commit/5d260681edff19852a270a235a615b04643ce171))


### Bug Fixes

* **deps:** deliver [#4271](https://github.com/stranske/Workflows/issues/4271) with supported runtime and intact evidence ([#4312](https://github.com/stranske/Workflows/issues/4312)) ([1c2aea7](https://github.com/stranske/Workflows/commit/1c2aea76eef7240c544d2acc3663de90a0cc9796))
* remove Python 3.12 from shared tools, starter workflows and integration template ([#4318](https://github.com/stranske/Workflows/issues/4318)) ([dd14434](https://github.com/stranske/Workflows/commit/dd144341915a773e985d37bccaab5080db7f0e95))
* **sync:** qualify unchanged canaries through exact merged-tree checks ([#4302](https://github.com/stranske/Workflows/issues/4302)) ([3372389](https://github.com/stranske/Workflows/commit/33723895c18efd8af9ee3942825c6ab87b7dcaa3))
* **sync:** reconcile historical receipts and explain refresh holds ([#4300](https://github.com/stranske/Workflows/issues/4300)) ([2687981](https://github.com/stranske/Workflows/commit/2687981f1b61c0bfa4e3c09b52bc1c0dcdf501a0))
* **sync:** reuse no-change qualification across campaign stages ([#4303](https://github.com/stranske/Workflows/issues/4303)) ([c18c14d](https://github.com/stranske/Workflows/commit/c18c14d945cb736e96982dcbb56ca56bfc185ed6))
* **verifier-shadow:** find every comparison run instead of the newest 100 artifacts ([#4322](https://github.com/stranske/Workflows/issues/4322)) ([a23fbb5](https://github.com/stranske/Workflows/commit/a23fbb5e1ecd08c49ad615fdda4ac47fd9c3afa5))
* **verifier:** capture text before incidental coverage inspection ([58eacc5](https://github.com/stranske/Workflows/commit/58eacc55b8605340eccc53015a33c429d0d19b0e))
* **verifier:** classify incidental coverage databases without waiving proof ([#4298](https://github.com/stranske/Workflows/issues/4298)) ([90f0b1f](https://github.com/stranske/Workflows/commit/90f0b1f11d42a8b8f7ea11e99e8e9d6f84856a0c))
* **verifier:** distinguish bounded coverage inspection from invalid bytes ([#4307](https://github.com/stranske/Workflows/issues/4307)) ([86450a7](https://github.com/stranske/Workflows/commit/86450a7a6ba26fdccc77ed50ce7876dc455689cc))
* **verifier:** retain lint-clean parser client keyword compatibility ([#4308](https://github.com/stranske/Workflows/issues/4308)) ([826ecfe](https://github.com/stranske/Workflows/commit/826ecfe743dc198aafb1b19c7d9b0b0ac4ff554e))
* **verify:** capture required text before incidental coverage inspection ([375f48c](https://github.com/stranske/Workflows/commit/375f48c9b203417f20afc91f2d98ed8ab9c2ce58))
* **verify:** recover strict original finals without provider replay ([#4301](https://github.com/stranske/Workflows/issues/4301)) ([09f28d1](https://github.com/stranske/Workflows/commit/09f28d153006f616918a3aca7bd77c182867d1f9))

## [1.45.0](https://github.com/stranske/Workflows/compare/v1.44.30...v1.45.0) (2026-10-27)


### Features

* **verifier:** authenticate additive corrective test scope ([#4290](https://github.com/stranske/Workflows/issues/4290)) ([7b81154](https://github.com/stranske/Workflows/commit/7b811549be05d2669b263082f210c6eeb9f5b4ce))

## [1.44.30](https://github.com/stranske/Workflows/compare/v1.44.29...v1.44.30) (2026-10-27)


### Bug Fixes

* **ci:** align coverage reference runtime with primary Python 3.14 ([#4272](https://github.com/stranske/Workflows/issues/4272)) ([2af4222](https://github.com/stranske/Workflows/commit/2af422251cb446cc4a3f424dfc8009e4aa9283d7))

## [1.44.29](https://github.com/stranske/Workflows/compare/v1.44.28...v1.44.29) (2026-10-26)


### Bug Fixes

* **coverage:** retain the full configured recovery window ([#4275](https://github.com/stranske/Workflows/issues/4275)) ([c20a9da](https://github.com/stranske/Workflows/commit/c20a9daf13c33818bf56b82f15b6fb5e3cda8461))
* **sync:** do not deduplicate partially current canaries ([#4279](https://github.com/stranske/Workflows/issues/4279)) ([26b84b6](https://github.com/stranske/Workflows/commit/26b84b6e6b90c751d5e1164d14664089c33eb415))

## [1.44.28](https://github.com/stranske/Workflows/compare/v1.44.27...v1.44.28) (2026-10-26)


### Bug Fixes

* **coverage:** accumulate guard recovery history across runs ([#4265](https://github.com/stranske/Workflows/issues/4265)) ([8dea3ea](https://github.com/stranske/Workflows/commit/8dea3ea460e7dcb246b6f7b7513b20e6116c4b51))

## [1.44.27](https://github.com/stranske/Workflows/compare/v1.44.26...v1.44.27) (2026-10-26)


### Bug Fixes

* **sync:** distribute resolved Gate context to path classifier ([#4266](https://github.com/stranske/Workflows/issues/4266)) ([04057ca](https://github.com/stranske/Workflows/commit/04057cad3a58fa55c292bb405affc0543159014c))

## [1.44.26](https://github.com/stranske/Workflows/compare/v1.44.25...v1.44.26) (2026-10-26)


### Bug Fixes

* **gate:** isolate summary inputs and handle nullable origins ([#4259](https://github.com/stranske/Workflows/issues/4259)) ([67829b6](https://github.com/stranske/Workflows/commit/67829b6145644352661b56f5251344cf952d0a64))
* **gate:** isolate untrusted failure diagnostics ([#4263](https://github.com/stranske/Workflows/issues/4263)) ([f0a2ed5](https://github.com/stranske/Workflows/commit/f0a2ed5934557d07d27123b53c98bd96c5bc95c7))

## [1.44.25](https://github.com/stranske/Workflows/compare/v1.44.24...v1.44.25) (2026-10-26)


### Bug Fixes

* **gate:** consume resolved seal in the summary action ([#4255](https://github.com/stranske/Workflows/issues/4255)) ([08e1896](https://github.com/stranske/Workflows/commit/08e1896a4e5847ef5c413badad6b16850375fcb1))

## [1.44.24](https://github.com/stranske/Workflows/compare/v1.44.23...v1.44.24) (2026-10-25)


### Bug Fixes

* **verifier:** bind launch correlation to authenticated result lifecycle ([#4252](https://github.com/stranske/Workflows/issues/4252)) ([89b37e3](https://github.com/stranske/Workflows/commit/89b37e3e0bce9f4dacf995228434de9f889bf95d))

## [1.44.23](https://github.com/stranske/Workflows/compare/v1.44.22...v1.44.23) (2026-10-25)


### Bug Fixes

* **verifier:** retain explicitly required comment proof end to end ([#4250](https://github.com/stranske/Workflows/issues/4250)) ([a11220f](https://github.com/stranske/Workflows/commit/a11220f413f2dc2ccc8724d37a2153cf83b2d165))

## [1.44.22](https://github.com/stranske/Workflows/compare/v1.44.21...v1.44.22) (2026-10-25)


### Bug Fixes

* **sync:** refresh resolver on sealed Gate recovery ([#4247](https://github.com/stranske/Workflows/issues/4247)) ([c7b3ed2](https://github.com/stranske/Workflows/commit/c7b3ed2de9cb3284341c5bb1601a253d290b49ba))

## [1.44.21](https://github.com/stranske/Workflows/compare/v1.44.20...v1.44.21) (2026-10-25)


### Bug Fixes

* **gate:** refresh sealed PR metadata without changing head bindings ([#4245](https://github.com/stranske/Workflows/issues/4245)) ([b9310cc](https://github.com/stranske/Workflows/commit/b9310ccb83f073b38c5f1150bdf3145f05620b4c))

## [1.44.20](https://github.com/stranske/Workflows/compare/v1.44.19...v1.44.20) (2026-10-25)


### Bug Fixes

* **verifier:** bootstrap provenance for historical retained outcomes ([#4242](https://github.com/stranske/Workflows/issues/4242)) ([99829d1](https://github.com/stranske/Workflows/commit/99829d194588de062d88cad093e53a838b0351b2))

## [1.44.19](https://github.com/stranske/Workflows/compare/v1.44.18...v1.44.19) (2026-10-25)


### Bug Fixes

* **verifier:** authenticated changed-input recovery for retained mixed outcomes ([#4239](https://github.com/stranske/Workflows/issues/4239)) ([#4240](https://github.com/stranske/Workflows/issues/4240)) ([ed496b6](https://github.com/stranske/Workflows/commit/ed496b6d7285fbc13df916b4d1cc1af8ae6f44b9))

## [1.44.18](https://github.com/stranske/Workflows/compare/v1.44.17...v1.44.18) (2026-10-25)


### Bug Fixes

* **verifier:** admit necessary whole inputs before optional packing ([9d125b8](https://github.com/stranske/Workflows/commit/9d125b85a395d8ba6853e51f50b90b718adcc782))
* **verifier:** preserve abbreviated duties and count necessary proof ([87d6d5c](https://github.com/stranske/Workflows/commit/87d6d5c5713af00a9962df9716ef8cd4356f04fb))
* **verifier:** preserve authenticated retained revalidation ([9a44c5e](https://github.com/stranske/Workflows/commit/9a44c5e644bc8d11b3d2f5d64d87f30948ef4c42))
* **verifier:** preserve parent on authenticated same-event retries ([aa9bbf9](https://github.com/stranske/Workflows/commit/aa9bbf93190901225755b7c160ea98d5f0fa5d2d))
* **verifier:** reconcile older pending retries and retain exact dedup ([c4c670a](https://github.com/stranske/Workflows/commit/c4c670a9d71990ac7fc4426edb2e7e9e658b9aa3))

## [1.44.17](https://github.com/stranske/Workflows/compare/v1.44.16...v1.44.17) (2026-10-25)


### Bug Fixes

* **verifier:** resolve selected artifact IDs beyond discovery bounds ([8fa4129](https://github.com/stranske/Workflows/commit/8fa41299a394fe2af46e910acbb0f733dc415b23))
* **verifier:** retain selected baseline proof through repeat events ([7bd37e7](https://github.com/stranske/Workflows/commit/7bd37e731a7906565ed6d2231724ca3bf5fefa83))
* **verifier:** retain selected comparison proof through recovery ([c503640](https://github.com/stranske/Workflows/commit/c5036409d5ce5b83f4fa288b583d909e10892a1f))

## [1.44.16](https://github.com/stranske/Workflows/compare/v1.44.15...v1.44.16) (2026-10-24)


### Bug Fixes

* **agents:** stage validated conflict resolutions in host helper ([#4232](https://github.com/stranske/Workflows/issues/4232)) ([8ff547d](https://github.com/stranske/Workflows/commit/8ff547d880df52b9bb9616f222135d05201f5145))
* **verifier:** capture required linked-source comments with provenance ([#4230](https://github.com/stranske/Workflows/issues/4230)) ([f854802](https://github.com/stranske/Workflows/commit/f85480290ffdf68334babc52907a9d8c5df63276))
* **verifier:** separate optional media from capture integrity ([#4233](https://github.com/stranske/Workflows/issues/4233)) ([52e0c6e](https://github.com/stranske/Workflows/commit/52e0c6eecabc9d150b2d551e9216d10c10c6c960))

## [1.44.15](https://github.com/stranske/Workflows/compare/v1.44.14...v1.44.15) (2026-10-24)


### Bug Fixes

* **keepalive:** forward evaluated PR base in consumer Codex caller ([#4228](https://github.com/stranske/Workflows/issues/4228)) ([8cefdbd](https://github.com/stranske/Workflows/commit/8cefdbdec6bd803ada62e7be46b492660fc2d30c))

## [1.44.14](https://github.com/stranske/Workflows/compare/v1.44.13...v1.44.14) (2026-10-24)


### Bug Fixes

* capture compressed verification evidence as typed assets ([#4226](https://github.com/stranske/Workflows/issues/4226)) ([1c8d5e1](https://github.com/stranske/Workflows/commit/1c8d5e10b2f782821f3809b04cfab29283759625))

## [1.44.13](https://github.com/stranske/Workflows/compare/v1.44.12...v1.44.13) (2026-10-24)


### Bug Fixes

* bind verifier publication to authoritative execution receipts ([#4222](https://github.com/stranske/Workflows/pull/4222)) ([4326fbe](https://github.com/stranske/Workflows/commit/4326fbe7df4cf856cf85e62d023fa17be04ab0b6))
* recover authenticated retained verifier output without model replay ([#4224](https://github.com/stranske/Workflows/issues/4224)) ([fe6a3d9](https://github.com/stranske/Workflows/commit/fe6a3d9f364c0cd8f0eed6261c320ccfcc9f494c))

## [1.44.12](https://github.com/stranske/Workflows/compare/v1.44.11...v1.44.12) (2026-10-24)


### Bug Fixes

* **verifier:** reconcile chunk coverage without losing review findings ([#4220](https://github.com/stranske/Workflows/issues/4220)) ([98583f6](https://github.com/stranske/Workflows/commit/98583f6fc77ac58e1952dc6ecfd68c8e10d2cc8f))

## [1.44.11](https://github.com/stranske/Workflows/compare/v1.44.10...v1.44.11) (2026-10-23)


### Bug Fixes

* **verifier:** retain required inputs through comparison and native admission ([#4218](https://github.com/stranske/Workflows/issues/4218)) ([8aec50e](https://github.com/stranske/Workflows/commit/8aec50e35fc47fd13e3706666aad3e642405704a))

## [1.44.10](https://github.com/stranske/Workflows/compare/v1.44.9...v1.44.10) (2026-10-23)


### Bug Fixes

* authenticate historical CI baselines without claiming current proof ([#4215](https://github.com/stranske/Workflows/issues/4215)) ([c412a4a](https://github.com/stranske/Workflows/commit/c412a4a418b3356c8e191642e0519595e1290dae))
* carry repeat verification through material events and retained outcomes ([#4216](https://github.com/stranske/Workflows/issues/4216)) ([d036a65](https://github.com/stranske/Workflows/commit/d036a6523bee0fe82d6e32220851b4952a3fa5ff))

## [1.44.9](https://github.com/stranske/Workflows/compare/v1.44.8...v1.44.9) (2026-10-23)


### Bug Fixes

* **verifier:** screen evaluate evidence by minimum availability ([#4203](https://github.com/stranske/Workflows/issues/4203)) ([f0fc47e](https://github.com/stranske/Workflows/commit/f0fc47eb5af6710a5fd7a69940cf6f763236053c))

## [1.44.8](https://github.com/stranske/Workflows/compare/v1.44.7...v1.44.8) (2026-10-23)


### Features

* **verifier:** enable a seven-day production shadow evaluation of seven configured candidate judges in parallel on compare-mode runs, with a daily report. These additional model calls add API cost and runtime for consumers using the reusable workflow at `@main`; shadow verdicts do not change production acceptance or promote models. Disable centrally with `enabled: false` in `config/verifier_shadow.json` or per repository with `VERIFIER_SHADOW=off` ([#4195](https://github.com/stranske/Workflows/pull/4195)).

### Bug Fixes

* harden weekly review cleanup and report exclusions ([#4187](https://github.com/stranske/Workflows/issues/4187)) ([d6fbd99](https://github.com/stranske/Workflows/commit/d6fbd9928c729f16f55987b0b1612ddcf6efeeb4))
* **verifier:** admit original requests for explicit evaluation ([#4199](https://github.com/stranske/Workflows/issues/4199)) ([6924f1d](https://github.com/stranske/Workflows/commit/6924f1d263cd79832404315a451448920b4421d9))

## [1.44.7](https://github.com/stranske/Workflows/compare/v1.44.6...v1.44.7) (2026-10-22)


### Bug Fixes

* **verifier:** accept Anthropic and retain evaluation failures ([#4188](https://github.com/stranske/Workflows/issues/4188)) ([b7ca998](https://github.com/stranske/Workflows/commit/b7ca99883dacdd0466055ab0cb3082dd0ee9a545))
* **verifier:** preserve inputs and isolate acceptance execution ([#4191](https://github.com/stranske/Workflows/issues/4191)) ([f3668b3](https://github.com/stranske/Workflows/commit/f3668b30212693d523dc3f1323f5341f73bfef80))

## [1.44.6](https://github.com/stranske/Workflows/compare/v1.44.5...v1.44.6) (2026-10-19)


### Bug Fixes

* **verifier:** authenticate report authors and bind follow-ups to the latest report ([#4129](https://github.com/stranske/Workflows/pull/4129)) ([288c41a](https://github.com/stranske/Workflows/commit/288c41a24f290314dacba6d37d0915ea1d06c31f))
* connect Gate failures and recovery to issue snapshots ([#4132](https://github.com/stranske/Workflows/issues/4132)) ([0611267](https://github.com/stranske/Workflows/commit/0611267790db5a705186cd091d274a9cab16c719))

## [1.44.5](https://github.com/stranske/Workflows/compare/v1.44.4...v1.44.5) (2026-10-18)


### Bug Fixes

* **verifier:** bind completion to current CI, criteria and artifact changes ([72e1ee3](https://github.com/stranske/Workflows/commit/72e1ee3195b630c3b18ceba4ad21a83e9ac222f0))
* **verifier:** finish evidence review and reconcile main ([b9fa545](https://github.com/stranske/Workflows/commit/b9fa54501230b1381256e05818b0146e95ce86f7))

## [1.44.4](https://github.com/stranske/Workflows/compare/v1.44.3...v1.44.4) (2026-10-18)


### Bug Fixes

* **sync:** share seal preconditions and recover refused Gate reruns ([#4118](https://github.com/stranske/Workflows/issues/4118)) ([a32266f](https://github.com/stranske/Workflows/commit/a32266fc59548fbeeae2387ea40ea5f91dd74723))

## [1.44.3](https://github.com/stranske/Workflows/compare/v1.44.2...v1.44.3) (2026-10-18)


### Bug Fixes

* **sync:** key canary refresh on rendered delivery digest ([#4111](https://github.com/stranske/Workflows/issues/4111)) ([52c45e0](https://github.com/stranske/Workflows/commit/52c45e0c74ccd64eeaafd6d43433381cef04a976))

## [1.44.2](https://github.com/stranske/Workflows/compare/v1.44.1...v1.44.2) (2026-10-18)


### Bug Fixes

* **keepalive:** recover from hosted Cursor startup failures ([#4103](https://github.com/stranske/Workflows/issues/4103)) ([1499fd5](https://github.com/stranske/Workflows/commit/1499fd504401f9fd39f95bf98dc19e86c8564fe9))
* **sync:** dispatch Gate for already-sealed canaries ([#4105](https://github.com/stranske/Workflows/issues/4105)) ([e337a3e](https://github.com/stranske/Workflows/commit/e337a3eb489900090f2f38ce6bde9ad9c0d50972))

## [1.44.1](https://github.com/stranske/Workflows/compare/v1.44.0...v1.44.1) (2026-10-18)


### Bug Fixes

* restore post-merge verifier evidence and visible outcomes ([#4099](https://github.com/stranske/Workflows/issues/4099)) ([d236389](https://github.com/stranske/Workflows/commit/d23638939bc6442cf52999be7d5cfe6186ffac3e))
* **sync:** drain seal-only canary Gate failures ([#4100](https://github.com/stranske/Workflows/issues/4100)) ([b346135](https://github.com/stranske/Workflows/commit/b346135ac7cf35e61835a7559701299e2a89d0cc))

## [1.44.0](https://github.com/stranske/Workflows/compare/v1.43.3...v1.44.0) (2026-10-18)


### Features

* deliver experiment tick-1792316622-stranske-workflows-3973 ([#4088](https://github.com/stranske/Workflows/issues/4088)) ([6b3cf80](https://github.com/stranske/Workflows/commit/6b3cf8015b48f60c64bcf538ce860d9967fa1e66))

## [1.43.3](https://github.com/stranske/Workflows/compare/v1.43.2...v1.43.3) (2026-10-18)


### Bug Fixes

* **maint71:** debounce canary refreshes and restore promotion handoffs ([#4069](https://github.com/stranske/Workflows/issues/4069)) ([f641a42](https://github.com/stranske/Workflows/commit/f641a42eae4419a444a15c7a4ec7961da4b48078))
* **verifier:** enforce merge CI and explain source closure decisions ([#4085](https://github.com/stranske/Workflows/issues/4085)) ([65347f1](https://github.com/stranske/Workflows/commit/65347f1f00cac4e0802c7a68e171ad1b6b569bd3))

## [1.43.2](https://github.com/stranske/Workflows/compare/v1.43.1...v1.43.2) (2026-10-18)


### Bug Fixes

* **maint71:** recognize exact dual preseal Gate failures ([#4073](https://github.com/stranske/Workflows/issues/4073)) ([e65185f](https://github.com/stranske/Workflows/commit/e65185f77a5f833b4e619c0baffc771d6750035f))
* mark strict registry callback argument unused ([#4072](https://github.com/stranske/Workflows/issues/4072)) ([db0054c](https://github.com/stranske/Workflows/commit/db0054c764e182081f0b5d2b006512e63557fa51))

## [1.43.1](https://github.com/stranske/Workflows/compare/v1.43.0...v1.43.1) (2026-10-18)


### Bug Fixes

* **ci:** complete Python 3.14 defaults and matrix contract ([#4048](https://github.com/stranske/Workflows/issues/4048)) ([9b9bdbf](https://github.com/stranske/Workflows/commit/9b9bdbf2febc32c0484ec412a1a15583d8b89519))
* **maint71:** advance verified staging holds to sealing ([#4064](https://github.com/stranske/Workflows/issues/4064)) ([f9f237d](https://github.com/stranske/Workflows/commit/f9f237d4995eb813f6cd1dc27221c8986d630d29))
* **maint71:** retain legacy status target urls ([#4066](https://github.com/stranske/Workflows/issues/4066)) ([7e10b64](https://github.com/stranske/Workflows/commit/7e10b64adea721d8e6ef407a317a7ff6b5585470))
* **verifier:** fingerprint source plan criteria for dedup ([#4061](https://github.com/stranske/Workflows/issues/4061)) ([08ad16e](https://github.com/stranske/Workflows/commit/08ad16ec7ccb0979c082eee63b09dbecbfa394e0))
* **verifier:** review complete file chunks and guard source closure ([#4037](https://github.com/stranske/Workflows/issues/4037)) ([021ec67](https://github.com/stranske/Workflows/commit/021ec67ef580c83a88402a1574e27ea34db14dde))

## [1.43.0](https://github.com/stranske/Workflows/compare/v1.42.0...v1.43.0) (2026-10-17)


### Features

* **repo-review:** author approved batches with per-item fallback ([#4058](https://github.com/stranske/Workflows/issues/4058)) ([dcd9db6](https://github.com/stranske/Workflows/commit/dcd9db6c72a9954c8f57bc98093ff10eda71836d))

## [1.42.0](https://github.com/stranske/Workflows/compare/v1.41.3...v1.42.0) (2026-10-17)


### Features

* **ci:** add daily CI time budget control ([#4050](https://github.com/stranske/Workflows/issues/4050)) ([833696a](https://github.com/stranske/Workflows/commit/833696a703b34b4bd9731365d0ad861f752261f6))

## [1.41.3](https://github.com/stranske/Workflows/compare/v1.41.2...v1.41.3) (2026-10-17)


### Bug Fixes

* **agents:** Cursor/Muse parity fixes; rewrite the add-an-agent guide; agy readiness evaluation ([#4040](https://github.com/stranske/Workflows/issues/4040)) ([26ab860](https://github.com/stranske/Workflows/commit/26ab860d82aea7cf530cc2cedfe9ad88ce475206))
* **keepalive:** never verify an agent's work with the same agent ([#4041](https://github.com/stranske/Workflows/issues/4041)) ([#4043](https://github.com/stranske/Workflows/issues/4043)) ([95773c2](https://github.com/stranske/Workflows/commit/95773c252ff4183e8aeeefda306ca5c8c64fd23d))

## [1.41.2](https://github.com/stranske/Workflows/compare/v1.41.1...v1.41.2) (2026-10-17)


### Bug Fixes

* **agents:** require affirmative intake routing evidence ([#4028](https://github.com/stranske/Workflows/issues/4028)) ([7674cde](https://github.com/stranske/Workflows/commit/7674cde6c49413db015a5de0224cd05b45fd2e54))
* **intake:** deliver receipt dependencies in preflight checkout ([#4032](https://github.com/stranske/Workflows/issues/4032)) ([fe5cfb0](https://github.com/stranske/Workflows/commit/fe5cfb07626399a78ab4ee7a368c6841548b1fff))
* **keepalive:** keep same-evaluate switch when prior agent label 404s ([#4029](https://github.com/stranske/Workflows/issues/4029)) ([45abe59](https://github.com/stranske/Workflows/commit/45abe59e15a750087ff395b41233819cdd2b7174))
* **sync:** refresh blocked stable canaries through Maint 68 ([#4030](https://github.com/stranske/Workflows/issues/4030)) ([efa95c0](https://github.com/stranske/Workflows/commit/efa95c0f3558823bab0fbf88286de883c41b1289))


### Performance Improvements

* **keepalive:** consolidate round scaffolding ([#4033](https://github.com/stranske/Workflows/issues/4033)) ([2419bcc](https://github.com/stranske/Workflows/commit/2419bccd89bcc8b053b866c95cd0f2b78b56b3f8))

## [1.41.1](https://github.com/stranske/Workflows/compare/v1.41.0...v1.41.1) (2026-10-17)


### Bug Fixes

* **keepalive:** switch agents immediately on provider rate limits ([#3997](https://github.com/stranske/Workflows/issues/3997)) ([992e312](https://github.com/stranske/Workflows/commit/992e31201c538c6c46975597b4f0f9221b743ae2))
* **verifier:** accept complete fenced semantic JSON responses ([#4017](https://github.com/stranske/Workflows/issues/4017)) ([d1070dc](https://github.com/stranske/Workflows/commit/d1070dc4dd8346b3bb66bc7515fdef02a4c6dd18))

## [1.41.0](https://github.com/stranske/Workflows/compare/v1.40.1...v1.41.0) (2026-10-17)


### Features

* **keepalive:** gate completion on named acceptance tests ([#3985](https://github.com/stranske/Workflows/issues/3985)) ([34f7b92](https://github.com/stranske/Workflows/commit/34f7b929a69d133d156ca27d2b6735ffdfd78e9d))


### Bug Fixes

* **ci:** stop Gate restarts on label events ([#3983](https://github.com/stranske/Workflows/issues/3983)) ([ac87cd8](https://github.com/stranske/Workflows/commit/ac87cd8fa400f3275276cee6ad9a324a8c36b422))
* **maint-coverage-guard:** keep the checkout the guard script lives in (part 3) ([#4006](https://github.com/stranske/Workflows/issues/4006)) ([0f49b4e](https://github.com/stranske/Workflows/commit/0f49b4e2f23597a32ee2e2dff7ef14d56c86f978))
* **sync:** deliver scripts/ledger_validate.py to consumers; guard script references ([#3993](https://github.com/stranske/Workflows/issues/3993)) ([2ae4ac4](https://github.com/stranske/Workflows/commit/2ae4ac47df67fc7cad7a2f3e4b31ea09fb1d2528))


### Performance Improvements

* **runners:** cache agent CLIs and hosted setup dependencies ([#3978](https://github.com/stranske/Workflows/issues/3978)) ([60b36d7](https://github.com/stranske/Workflows/commit/60b36d7c5228b99610be4712a4da0db2517c7339))

## [1.40.1](https://github.com/stranske/Workflows/compare/v1.40.0...v1.40.1) (2026-10-17)


### Bug Fixes

* **artifact-cache:** an exact producer run is the identity of the artifact (Maint Coverage Guard, part 2) ([#4004](https://github.com/stranske/Workflows/issues/4004)) ([701ffc7](https://github.com/stranske/Workflows/commit/701ffc7cdd7ceca7e17da277f9d7d0e73178c383))
* **artifact-cache:** list only the requested artifact name (Maint Coverage Guard failed 40 of 40 runs) ([#4002](https://github.com/stranske/Workflows/issues/4002)) ([d3ac27c](https://github.com/stranske/Workflows/commit/d3ac27c7a15f8af949881f710721e5843239d828))

## [1.40.0](https://github.com/stranske/Workflows/compare/v1.39.0...v1.40.0) (2026-10-17)


### Features

* **belt:** enable belt for Cursor and gate belt-capable agents with a test ([#3929](https://github.com/stranske/Workflows/issues/3929)) ([#3940](https://github.com/stranske/Workflows/issues/3940)) ([ef4c325](https://github.com/stranske/Workflows/commit/ef4c325b6635cf1434b635b98355d75dd0a00c2b))
* **belt:** enable belt for Muse (registry + belt test), after the Cursor belt canary ([#3992](https://github.com/stranske/Workflows/issues/3992)) ([8e7fcfd](https://github.com/stranske/Workflows/commit/8e7fcfd78bfe1d22547dc0a17b3edb14a1d0b9e6))
* **health:** daily auth/presence checks for the Cursor and Muse runners ([#3931](https://github.com/stranske/Workflows/issues/3931)) ([#3939](https://github.com/stranske/Workflows/issues/3939)) ([ce72ade](https://github.com/stranske/Workflows/commit/ce72ade667d0ed11c94767e047f3b2854db8fa5b))
* **intake:** agent-neutral post_agent_comment input and a routing test that runs the real normalize step ([#3930](https://github.com/stranske/Workflows/issues/3930)) ([#3941](https://github.com/stranske/Workflows/issues/3941)) ([3c025ca](https://github.com/stranske/Workflows/commit/3c025ca8df6c17d840b1e59b2ccc653ba1211b72))
* **intake:** choose default intake agent from route weights and pool capacity ([#3991](https://github.com/stranske/Workflows/issues/3991)) ([fc143d1](https://github.com/stranske/Workflows/commit/fc143d1b7cb8a4fa90548999ca7bbe00fcb00a11))


### Bug Fixes

* **guard:** require explicit registry enabled flags ([#3921](https://github.com/stranske/Workflows/issues/3921)) ([f23c81b](https://github.com/stranske/Workflows/commit/f23c81b74f90789d98f91cec80d8cdec327d3915))
* **intake:** honor registry invitation commands and assignees ([#3963](https://github.com/stranske/Workflows/issues/3963)) ([adb78bb](https://github.com/stranske/Workflows/commit/adb78bb82da861673dca67b888fd94c00278539b))
* **intake:** preserve dispatch defaults and verify the actual runner ([#3945](https://github.com/stranske/Workflows/issues/3945)) ([12cea89](https://github.com/stranske/Workflows/commit/12cea89599a67c3004d1d469d669c2daa33dfd35))
* **keepalive:** name the HTTP error message in authoritative storage failure logs ([#3924](https://github.com/stranske/Workflows/issues/3924)) ([#3942](https://github.com/stranske/Workflows/issues/3942)) ([e7f62bb](https://github.com/stranske/Workflows/commit/e7f62bb573bf56641e18e98e716895ab9a6b08df))
* **muse:** attribute hosted commits to Muse ([#3959](https://github.com/stranske/Workflows/issues/3959)) ([b460d52](https://github.com/stranske/Workflows/commit/b460d52197abc72095a615555d1676f463a41cd9))
* **runner:** prevent credential leaks in storage diagnostics ([#3961](https://github.com/stranske/Workflows/issues/3961)) ([825fde1](https://github.com/stranske/Workflows/commit/825fde1d7ae8344f3aace8594742cd95ae2501fd))
* **sync:** validate and report automatic canary promotion ([#3990](https://github.com/stranske/Workflows/issues/3990)) ([242660f](https://github.com/stranske/Workflows/commit/242660f371eab11e79df16d12c3bc96faa9bc46e))
* **verifier:** bind historical manual runs to exact target evidence ([#3994](https://github.com/stranske/Workflows/issues/3994)) ([d0ac30b](https://github.com/stranske/Workflows/commit/d0ac30bcd380785360ea7f4b469d386785dbfee6))
* **verifier:** retain complete artifact bytes before native review ([#3951](https://github.com/stranske/Workflows/issues/3951)) ([e015a93](https://github.com/stranske/Workflows/commit/e015a93aaa27bc613a979a0e10329a7d9f84b0ed))
* **verifier:** satisfy the consumer N806 rule so lint-ruff is green after sync ([#3925](https://github.com/stranske/Workflows/issues/3925)) ([#3927](https://github.com/stranske/Workflows/issues/3927)) ([23cd4a9](https://github.com/stranske/Workflows/commit/23cd4a94bdb0451fb6f4582a179fcc17684ebd5c))


### Performance Improvements

* **tests:** bound verifier grammar matrices and report CI growth ([#3950](https://github.com/stranske/Workflows/issues/3950)) ([a1a8267](https://github.com/stranske/Workflows/commit/a1a82675c0f0ce4b723d66b3fba88b84e3852026))

## [1.39.0](https://github.com/stranske/Workflows/compare/v1.38.17...v1.39.0) (2026-10-16)


### Features

* **agents:** add Muse runner and route keepalive/autofix/followups to it ([#3918](https://github.com/stranske/Workflows/issues/3918), [#3919](https://github.com/stranske/Workflows/issues/3919)) ([#3934](https://github.com/stranske/Workflows/issues/3934)) ([6652395](https://github.com/stranske/Workflows/commit/66523955ca15380d797db86dce8b5ae44c3df685))


### Bug Fixes

* **review:** preserve scoped approvals across weekly backlog refreshes ([#3933](https://github.com/stranske/Workflows/issues/3933)) ([43096bf](https://github.com/stranske/Workflows/commit/43096bff240b6fc5c89bb229f992a49a663fece4))

## [1.38.17](https://github.com/stranske/Workflows/compare/v1.38.16...v1.38.17) (2026-10-16)


### Bug Fixes

* **sync:** use integration checks for generated deliveries ([#3932](https://github.com/stranske/Workflows/issues/3932)) ([e64564f](https://github.com/stranske/Workflows/commit/e64564f1f53eb50d79f07ffb77a1b52cce4c8eb5))

## [1.38.16](https://github.com/stranske/Workflows/compare/v1.38.15...v1.38.16) (2026-10-16)


### Bug Fixes

* **registry:** explicitly preserve enabled routes before strict parsing ([#3922](https://github.com/stranske/Workflows/issues/3922)) ([b633a3a](https://github.com/stranske/Workflows/commit/b633a3a6f61b8c95cf186c10444b6895f3005e9c))
* **verifier:** keep historical diagnostics out of positive evidence selection ([#3917](https://github.com/stranske/Workflows/issues/3917)) ([e117d4e](https://github.com/stranske/Workflows/commit/e117d4e278e07c6f418aaad355f49a6b11aa2e7d))

## [1.38.15](https://github.com/stranske/Workflows/compare/v1.38.14...v1.38.15) (2026-10-16)


### Bug Fixes

* **guard:** bind fork success to evaluated policy labels ([#3911](https://github.com/stranske/Workflows/issues/3911)) ([7462753](https://github.com/stranske/Workflows/commit/74627534235e01356a8fce1a5937de0dedc399e1))

## [1.38.14](https://github.com/stranske/Workflows/compare/v1.38.13...v1.38.14) (2026-10-15)


### Bug Fixes

* **verifier:** keep bounded product storage separate from review evidence ([#3910](https://github.com/stranske/Workflows/issues/3910)) ([5c1f0c0](https://github.com/stranske/Workflows/commit/5c1f0c0ad8fe65bea66cdc90a6d792c7c0af7b80))

## [1.38.13](https://github.com/stranske/Workflows/compare/v1.38.12...v1.38.13) (2026-10-15)


### Bug Fixes

* **repo-review:** filter excluded parent references before counts and routing ([#3914](https://github.com/stranske/Workflows/issues/3914)) ([5617c29](https://github.com/stranske/Workflows/commit/5617c29b8f1203288f9678a00be7b6897758c5c1))

## [1.38.12](https://github.com/stranske/Workflows/compare/v1.38.11...v1.38.12) (2026-10-15)


### Bug Fixes

* **repo-review:** exclude no-output repositories before evaluator discovery ([#3912](https://github.com/stranske/Workflows/issues/3912)) ([589508a](https://github.com/stranske/Workflows/commit/589508aa6cbfc2d49e1d0471455877b3cc27d6f2))

## [1.38.11](https://github.com/stranske/Workflows/compare/v1.38.10...v1.38.11) (2026-10-15)


### Bug Fixes

* **verifier:** accept validated grouped shared-span joins ([#3907](https://github.com/stranske/Workflows/issues/3907)) ([1b6d031](https://github.com/stranske/Workflows/commit/1b6d03165d41604afd20531374dfbd23cbec8dae))

## [1.38.10](https://github.com/stranske/Workflows/compare/v1.38.9...v1.38.10) (2026-10-15)


### Bug Fixes

* declare explicit retention for all workflow artifact uploads ([#3873](https://github.com/stranske/Workflows/issues/3873)) ([0d5eec1](https://github.com/stranske/Workflows/commit/0d5eec17ff52fa21e6cfb15735688de7a112e7e0))
* **guard:** preserve writable fork status boundary ([#3900](https://github.com/stranske/Workflows/issues/3900)) ([8ec052a](https://github.com/stranske/Workflows/commit/8ec052a1fdc32319165011a7e465d6710c7ef4b5))

## [1.38.9](https://github.com/stranske/Workflows/compare/v1.38.8...v1.38.9) (2026-10-14)


### Bug Fixes

* recognize report evidence delivery ([#3902](https://github.com/stranske/Workflows/issues/3902)) ([5d0a45e](https://github.com/stranske/Workflows/commit/5d0a45e49297b13968e402020a8b26284bd1907b))
* satisfy synced verifier mypy checks ([#3899](https://github.com/stranske/Workflows/issues/3899)) ([1589f25](https://github.com/stranske/Workflows/commit/1589f25af32ac1b31ea1ac44f7399f8d46b565ee))
* **verifier:** retain filename-qualified quantified comment destinations ([#3890](https://github.com/stranske/Workflows/issues/3890)) ([b087737](https://github.com/stranske/Workflows/commit/b087737e696bc965ae8c933bd8d511eb1d686613))

## [1.38.8](https://github.com/stranske/Workflows/compare/v1.38.7...v1.38.8) (2026-10-14)


### Bug Fixes

* **proof:** accept executed parametrized base pytest selectors ([#3895](https://github.com/stranske/Workflows/issues/3895)) ([89221dd](https://github.com/stranske/Workflows/commit/89221ddd2a8161e90ba8e175fc601eebb7744320))
* **verifier:** recognize active command-output send deliveries ([#3894](https://github.com/stranske/Workflows/issues/3894)) ([e0a8925](https://github.com/stranske/Workflows/commit/e0a8925c70f8a3a47b2611bc9653b3cc384fff3c))
* **verifier:** verify full patch bytes and reject lossy artifact text ([#3896](https://github.com/stranske/Workflows/issues/3896)) ([35e4a87](https://github.com/stranske/Workflows/commit/35e4a877cf00286aad347d1d583c97d7ed62f7d8))

## [1.38.7](https://github.com/stranske/Workflows/compare/v1.38.6...v1.38.7) (2026-10-14)


### Bug Fixes

* **verifier:** retain artifact and review-comment evidence destinations ([#3867](https://github.com/stranske/Workflows/issues/3867)) ([51f8663](https://github.com/stranske/Workflows/commit/51f86637d51b4478fc8e80ce2648ed2d645293c5))

## [1.38.6](https://github.com/stranske/Workflows/compare/v1.38.5...v1.38.6) (2026-10-14)


### Bug Fixes

* **campaign:** enforce owner exclusion before discovery and reconciliation ([#3882](https://github.com/stranske/Workflows/issues/3882)) ([2ddebbb](https://github.com/stranske/Workflows/commit/2ddebbb8a6170cec1584c15f80bdcaef917d8d5a))

## [1.38.5](https://github.com/stranske/Workflows/compare/v1.38.4...v1.38.5) (2026-10-14)


### Bug Fixes

* **maint71:** bind native acceptance to required task-author mention ([#3888](https://github.com/stranske/Workflows/issues/3888)) ([0b56dea](https://github.com/stranske/Workflows/commit/0b56deae99e69730522536be1e42655714176a7d))
* **maint71:** prefer browser permalink for REST review binding ([#3887](https://github.com/stranske/Workflows/issues/3887)) ([6ada8aa](https://github.com/stranske/Workflows/commit/6ada8aa207676aac237a78706eb7448603c0d591))
* **maint71:** verify bound native conversation dispositions ([#3885](https://github.com/stranske/Workflows/issues/3885)) ([78eaf71](https://github.com/stranske/Workflows/commit/78eaf7184f6f94fb75ef8262d7e384bbb180618a))
* **verifier:** derive capture obligation manifest from context coverage ([#3831](https://github.com/stranske/Workflows/issues/3831)) ([62f615e](https://github.com/stranske/Workflows/commit/62f615e61d2e2d5b2c1f47ed276c1c577b68ad09))

## [1.38.4](https://github.com/stranske/Workflows/compare/v1.38.3...v1.38.4) (2026-10-14)


### Bug Fixes

* **health83:** enforce owner exclusions before campaign evidence discovery ([#3877](https://github.com/stranske/Workflows/issues/3877)) ([74b820f](https://github.com/stranske/Workflows/commit/74b820f8db652f067d1bde2ce8645b68b3e918ff))
* **sync:** deliver bound finding tasks through reviewer conversation transport ([#3879](https://github.com/stranske/Workflows/issues/3879)) ([4cbbe1d](https://github.com/stranske/Workflows/commit/4cbbe1d3b47b0853a21fe1324376ee61475a0351))

## [1.38.3](https://github.com/stranske/Workflows/compare/v1.38.2...v1.38.3) (2026-10-13)


### Bug Fixes

* skip receipt-free cancelled keepalive reports ([#3874](https://github.com/stranske/Workflows/issues/3874)) ([690ecd3](https://github.com/stranske/Workflows/commit/690ecd34cff68f29c50f65b2ae4ae4dd76970142))

## [1.38.2](https://github.com/stranske/Workflows/compare/v1.38.1...v1.38.2) (2026-10-12)


### Bug Fixes

* **evidence:** refresh pair-generation README hash ([#3869](https://github.com/stranske/Workflows/issues/3869)) ([3d3adf9](https://github.com/stranske/Workflows/commit/3d3adf980b63f7027e393f7efb2d262ff7e80733))
* **repo-review:** bind source evidence and validate issue bodies ([#3852](https://github.com/stranske/Workflows/issues/3852)) ([6de1fdf](https://github.com/stranske/Workflows/commit/6de1fdf9d46a611a8c30d9ff76a3ea6856957841))
* report unresolved keepalive rounds before target failure ([#3841](https://github.com/stranske/Workflows/issues/3841)) ([1cefedd](https://github.com/stranske/Workflows/commit/1cefedd44b599645a78b7b1035fe57cf33345c67))

## [1.38.1](https://github.com/stranske/Workflows/compare/v1.38.0...v1.38.1) (2026-10-12)


### Bug Fixes

* **guard:** publish exact-head status and block missing declared checks ([#3860](https://github.com/stranske/Workflows/issues/3860)) ([e34814e](https://github.com/stranske/Workflows/commit/e34814e667eb9018c3a5e93ba0dfe4191936ec5a))

## [1.38.0](https://github.com/stranske/Workflows/compare/v1.37.40...v1.38.0) (2026-10-12)


### Features

* **delegation:** consume route-weights exploration challengers ([#3857](https://github.com/stranske/Workflows/issues/3857)) ([aceb2f8](https://github.com/stranske/Workflows/commit/aceb2f869bd5b38f810b19b1a7c401936f91a106))

## [1.37.40](https://github.com/stranske/Workflows/compare/v1.37.39...v1.37.40) (2026-10-12)


### Bug Fixes

* bound LangSmith fleet artifact discovery ([#3846](https://github.com/stranske/Workflows/issues/3846)) ([62e278c](https://github.com/stranske/Workflows/commit/62e278cdfcd8cae23159626be5e124e594e07e83))

## [1.37.39](https://github.com/stranske/Workflows/compare/v1.37.38...v1.37.39) (2026-10-12)


### Bug Fixes

* keep timeout checkpoints free of runtime artifacts ([#3842](https://github.com/stranske/Workflows/issues/3842)) ([3386b2f](https://github.com/stranske/Workflows/commit/3386b2fee49fbd478b2791f3f3b921359e607864))
* **maint-71:** block generated deliveries on consumer-declared failed checks ([#3847](https://github.com/stranske/Workflows/issues/3847)) ([19ab61a](https://github.com/stranske/Workflows/commit/19ab61a1e281791e915e512407fffa20515600bb))
* **sync:** preserve dev-tool final finding verification bindings ([#3850](https://github.com/stranske/Workflows/issues/3850)) ([c4a8d16](https://github.com/stranske/Workflows/commit/c4a8d16d5d48464ea5a9108a129f3c634eb0b6ed))
* **verifier:** retain artifact and review-comment evidence destinations ([#3836](https://github.com/stranske/Workflows/issues/3836)) ([fe15da5](https://github.com/stranske/Workflows/commit/fe15da509a833c5c838a5d3c675e8503873d17e2))

## [1.37.38](https://github.com/stranske/Workflows/compare/v1.37.37...v1.37.38) (2026-10-11)


### Bug Fixes

* **autofix:** classify Hypothesis as a test dependency in canonical and consumer/integration guidance ([#3834](https://github.com/stranske/Workflows/pull/3834)) ([af65422](https://github.com/stranske/Workflows/commit/af65422cdf606647c4d10890d444d00cdde00828))
* **keepalive:** report why the reporter skipped instead of failing the run ([#3843](https://github.com/stranske/Workflows/issues/3843)) ([71d06db](https://github.com/stranske/Workflows/commit/71d06db4c6271bb762e54e21413d61cb9ae97302))

## [1.37.37](https://github.com/stranske/Workflows/compare/v1.37.36...v1.37.37) (2026-10-11)


### Bug Fixes

* **verifier:** retain bounded full expanded diff input ([#3828](https://github.com/stranske/Workflows/issues/3828)) ([7c59d68](https://github.com/stranske/Workflows/commit/7c59d68809bf76d05ac4d912dfc358e2acc1b02f))

## [1.37.36](https://github.com/stranske/Workflows/compare/v1.37.35...v1.37.36) (2026-10-11)


### Bug Fixes

* **verifier:** retain bounded expanded acceptance evidence ([#3827](https://github.com/stranske/Workflows/issues/3827)) ([934e14c](https://github.com/stranske/Workflows/commit/934e14ce4641911e7391a316ec050271452298a2))

## [1.37.35](https://github.com/stranske/Workflows/compare/v1.37.34...v1.37.35) (2026-10-10)


### Bug Fixes

* **keepalive:** preserve authored checklists in ambiguous summaries ([#3824](https://github.com/stranske/Workflows/issues/3824)) ([653c14a](https://github.com/stranske/Workflows/commit/653c14a70a92705069f242aae6f5595bc7ba0889))
* **maint78:** install planner dependencies before readiness report ([#3826](https://github.com/stranske/Workflows/issues/3826)) ([e11fc12](https://github.com/stranske/Workflows/commit/e11fc12c3bb35cc3ceb72dc34cdd634b9e8b5945))
* recover exact native capacity for expanded verification ([#3822](https://github.com/stranske/Workflows/issues/3822)) ([ae4f0c8](https://github.com/stranske/Workflows/commit/ae4f0c8ac4ddbfd89b55112773d2917a1d4be5d6))

## [1.37.34](https://github.com/stranske/Workflows/compare/v1.37.33...v1.37.34) (2026-10-10)


### Bug Fixes

* **keepalive:** retain nested authored section aliases ([#3817](https://github.com/stranske/Workflows/issues/3817)) ([71357a2](https://github.com/stranske/Workflows/commit/71357a2a38033302e99ba3276bbb82dbe35c7b65))
* **verifier:** recover bounded evidence and check native input capacity ([#3821](https://github.com/stranske/Workflows/issues/3821)) ([cfeff10](https://github.com/stranske/Workflows/commit/cfeff10dd0213068fcc5ee893323d445a6ecc341))

## [1.37.33](https://github.com/stranske/Workflows/compare/v1.37.32...v1.37.33) (2026-10-10)


### Bug Fixes

* **sync:** cover flat Python modules and named checklist evidence ([#3802](https://github.com/stranske/Workflows/issues/3802)) ([427798d](https://github.com/stranske/Workflows/commit/427798df1c0dd46a39d1f94e809b8959952d9ca4))

## [1.37.32](https://github.com/stranske/Workflows/compare/v1.37.31...v1.37.32) (2026-10-07)


### Bug Fixes

* **checks:** bind required status publisher across events ([#3813](https://github.com/stranske/Workflows/issues/3813)) ([f3efbfc](https://github.com/stranske/Workflows/commit/f3efbfc4d4ee95fb584057885c7cc985be0ca5c2))

## [1.37.31](https://github.com/stranske/Workflows/compare/v1.37.30...v1.37.31) (2026-10-07)


### Bug Fixes

* **maint82:** recognize canonical review bot identities ([#3810](https://github.com/stranske/Workflows/issues/3810)) ([efcbe22](https://github.com/stranske/Workflows/commit/efcbe223069288a75c584b0a9ce5e230774cad24))
* reconcile numeric Actions API cap in Health 83 ([#3805](https://github.com/stranske/Workflows/issues/3805)) ([7793e35](https://github.com/stranske/Workflows/commit/7793e353f5d0832a48af798371a350171f5a47fe))
* scan net changed headers after base integration ([#3806](https://github.com/stranske/Workflows/issues/3806)) ([32d6ab8](https://github.com/stranske/Workflows/commit/32d6ab80022c2871efc0cbbd8c5a6a3c8d9553cb))
* **verifier:** preserve trailing rename filename bytes ([#3807](https://github.com/stranske/Workflows/issues/3807)) ([25d10fb](https://github.com/stranske/Workflows/commit/25d10fbbd2134e3779657734c773fe8f5dc916fb))

## [1.37.30](https://github.com/stranske/Workflows/compare/v1.37.29...v1.37.30) (2026-10-07)


### Bug Fixes

* **health83:** bound dense workflow-run evidence windows ([#3801](https://github.com/stranske/Workflows/issues/3801)) ([91c1131](https://github.com/stranske/Workflows/commit/91c1131e0b3b323d1eb105ad3fa1d44827189c7c))
* reject conflicting title and metadata issue bindings ([#3800](https://github.com/stranske/Workflows/issues/3800)) ([35552aa](https://github.com/stranske/Workflows/commit/35552aa22e794fbed1a6ee59d4942ede66fa386e))

## [1.37.29](https://github.com/stranske/Workflows/compare/v1.37.28...v1.37.29) (2026-10-07)


### Bug Fixes

* **checks:** bind empty scenarios to exact skipped caller evidence ([#3798](https://github.com/stranske/Workflows/issues/3798)) ([7e51497](https://github.com/stranske/Workflows/commit/7e51497acabcc76e8ce9e343a169015b21cc3920))
* **maint52:** regenerate transitive locks before dev-tool delivery ([#3785](https://github.com/stranske/Workflows/issues/3785)) ([89be005](https://github.com/stranske/Workflows/commit/89be00518ca4770be9dd9d746273b9aabbd87203))
* validate only changed attempt index blobs after migration ([#3797](https://github.com/stranske/Workflows/issues/3797)) ([b4c5c6b](https://github.com/stranske/Workflows/commit/b4c5c6bb92c5571e2c5e5c9f65fa45484446fa4d))
* **verifier:** bounded input-coverage recovery for large source repairs ([#3786](https://github.com/stranske/Workflows/issues/3786)) ([72611af](https://github.com/stranske/Workflows/commit/72611afbe75b34b9145b8469dddb15c35ac3cfef))
* **verifier:** preserve alternative evidence destinations and passive CI logs ([#3796](https://github.com/stranske/Workflows/issues/3796)) ([ed90456](https://github.com/stranske/Workflows/commit/ed90456ff075ac88138972b38a74cb4476bd8fed))

## [1.37.28](https://github.com/stranske/Workflows/compare/v1.37.27...v1.37.28) (2026-10-07)


### Bug Fixes

* establish authenticated Gate status app provenance ([#3791](https://github.com/stranske/Workflows/issues/3791)) ([fe47f93](https://github.com/stranske/Workflows/commit/fe47f93273d6349d680e633f121d3e37a1ca50fe))

## [1.37.27](https://github.com/stranske/Workflows/compare/v1.37.26...v1.37.27) (2026-10-06)


### Bug Fixes

* **verifier:** preserve historical plural release provenance ([#3789](https://github.com/stranske/Workflows/issues/3789)) ([826b2bb](https://github.com/stranske/Workflows/commit/826b2bb7fb15682c87a0b766495e976814edaede))

## [1.37.26](https://github.com/stranske/Workflows/compare/v1.37.25...v1.37.26) (2026-10-06)


### Bug Fixes

* **verifier:** preserve release provenance for historical fixes ([#3782](https://github.com/stranske/Workflows/issues/3782)) ([52712f2](https://github.com/stranske/Workflows/commit/52712f28d058ba1b3d6f1b7ad27e7cdb40f48e28))

## [1.37.25](https://github.com/stranske/Workflows/compare/v1.37.24...v1.37.25) (2026-10-06)


### Bug Fixes

* **checks:** require explicit exact-head suite evidence ([#3783](https://github.com/stranske/Workflows/issues/3783)) ([1745500](https://github.com/stranske/Workflows/commit/174550086287e800f1d87e8ff880594d239423ed))

## [1.37.24](https://github.com/stranske/Workflows/compare/v1.37.23...v1.37.24) (2026-10-06)


### Bug Fixes

* **checks:** recover retained workflow runs from exact-head suites ([#3780](https://github.com/stranske/Workflows/issues/3780)) ([31e6e01](https://github.com/stranske/Workflows/commit/31e6e01e7b5d8e0507b76fa9f9738bc405bbd32d))
* **verifier:** common proof objects and PR-contained comments ([#3774](https://github.com/stranske/Workflows/issues/3774)) ([23cfcb1](https://github.com/stranske/Workflows/commit/23cfcb161d3805e91971dce43f0daf6df28d1dc9))

## [1.37.23](https://github.com/stranske/Workflows/compare/v1.37.22...v1.37.23) (2026-10-06)


### Bug Fixes

* **deliberate-break:** reject unexecuted base tests ([#3775](https://github.com/stranske/Workflows/issues/3775)) ([8f7c9ed](https://github.com/stranske/Workflows/commit/8f7c9ed0966ef7c79d78c81fb3435ff0d5732d57))
* **pr-meta:** preserve authored descriptions across body syncs ([#3765](https://github.com/stranske/Workflows/issues/3765)) ([7e6583e](https://github.com/stranske/Workflows/commit/7e6583ea28e967c2deff35efef995dc81273a630))

## [1.37.22](https://github.com/stranske/Workflows/compare/v1.37.21...v1.37.22) (2026-10-06)


### Bug Fixes

* **verifier:** preserve named actor delivery boundaries ([#3767](https://github.com/stranske/Workflows/issues/3767)) ([596c11f](https://github.com/stranske/Workflows/commit/596c11fd9791ffa3397d863429ac85fe5eb4fc09))
* **verifier:** preserve presence polarity and shared delivery vocabulary ([#3772](https://github.com/stranske/Workflows/issues/3772)) ([5656aa9](https://github.com/stranske/Workflows/commit/5656aa96fc0f4f2d0525d42c40c15694ca2c949d))

## [1.37.21](https://github.com/stranske/Workflows/compare/v1.37.20...v1.37.21) (2026-10-05)


### Bug Fixes

* **verifier:** retain artifact discovery for incidental status links ([#3768](https://github.com/stranske/Workflows/issues/3768)) ([2897731](https://github.com/stranske/Workflows/commit/289773105ecc6207a2e528806a482821c84d53bf))

## [1.37.20](https://github.com/stranske/Workflows/compare/v1.37.19...v1.37.20) (2026-10-05)


### Bug Fixes

* **verifier:** share put/place delivery and product-response vocabulary ([#3764](https://github.com/stranske/Workflows/issues/3764)) ([8b3b8f8](https://github.com/stranske/Workflows/commit/8b3b8f817060325ea4045b5ad62402e5cbafb0ee))

## [1.37.19](https://github.com/stranske/Workflows/compare/v1.37.18...v1.37.19) (2026-10-05)


### Bug Fixes

* **sync:** retain generated related-issue source binding ([#3760](https://github.com/stranske/Workflows/issues/3760)) ([8e0a990](https://github.com/stranske/Workflows/commit/8e0a99085e975a4fcb6fa0593555fa8eff58f9e3))
* **sync:** retry one verified terminal reviewer failure ([#3761](https://github.com/stranske/Workflows/issues/3761)) ([2dcf3ed](https://github.com/stranske/Workflows/commit/2dcf3ed463d9026e944af50d18168d0e2e2fc131))
* **verifier:** enforce mandatory comment evidence presence ([#3762](https://github.com/stranske/Workflows/issues/3762)) ([d8dfcd8](https://github.com/stranske/Workflows/commit/d8dfcd853a753e5fc7ff3062e2c177a2c1ba1d69))
* **verifier:** floor unavailable linked-issue discovery ([#3763](https://github.com/stranske/Workflows/issues/3763)) ([8ebb895](https://github.com/stranske/Workflows/commit/8ebb89596d13e08546641b14749087c036b57add))
* **verifier:** preserve complete destination-specific evidence ([#3759](https://github.com/stranske/Workflows/issues/3759)) ([747217d](https://github.com/stranske/Workflows/commit/747217d61492364cf523f64d6046ed761902a875))
* **verifier:** recognize submit delivery and let product capability ([#3754](https://github.com/stranske/Workflows/issues/3754)) ([7d35ca1](https://github.com/stranske/Workflows/commit/7d35ca1d612f88b50ead70fe2b30fc5e41ca15bd))

## [1.37.18](https://github.com/stranske/Workflows/compare/v1.37.17...v1.37.18) (2026-10-05)


### Bug Fixes

* **sync:** prefer explicit closing titles over incidental body references ([#3755](https://github.com/stranske/Workflows/issues/3755)) ([e2c761a](https://github.com/stranske/Workflows/commit/e2c761a12d022816d7584d63e8f955535f6047e0))
* **sync:** preserve explicit closing title provenance ([#3752](https://github.com/stranske/Workflows/issues/3752)) ([340ea46](https://github.com/stranske/Workflows/commit/340ea4656487e790e194a3d00f7257c5a82a8b17))
* **verifier:** retrieve non-closing source issue contracts ([609b32e](https://github.com/stranske/Workflows/commit/609b32ef4823f6856385a44e9838ac368af9e159))

## [1.37.17](https://github.com/stranske/Workflows/compare/v1.37.16...v1.37.17) (2026-10-05)


### Bug Fixes

* **pr-meta:** keep related issues non-closing across body syncs ([#3745](https://github.com/stranske/Workflows/issues/3745)) ([9bf99ef](https://github.com/stranske/Workflows/commit/9bf99ef1d953cda828e72381518945b5e9c1f61e))
* **verifier:** include bounded body in overall evidence availability ([#3749](https://github.com/stranske/Workflows/issues/3749)) ([d907273](https://github.com/stranske/Workflows/commit/d9072731eb34f5efce958129bcb36569283a71b2))
* **verifier:** isolate evidence channels and acceptance list items ([#3750](https://github.com/stranske/Workflows/issues/3750)) ([a388218](https://github.com/stranske/Workflows/commit/a3882189dcb162120cdf25ca584abecebd98d638))
* **verifier:** share delivery aliases and preserve evidence boundaries ([#3747](https://github.com/stranske/Workflows/issues/3747)) ([6b45c2f](https://github.com/stranske/Workflows/commit/6b45c2fa08b252c75ce99ea40d506320625bc3c1))

## [1.37.16](https://github.com/stranske/Workflows/compare/v1.37.15...v1.37.16) (2026-10-04)


### Bug Fixes

* **verifier:** complete evidence destinations and preserve diagnostics ([#3740](https://github.com/stranske/Workflows/issues/3740)) ([2f0631e](https://github.com/stranske/Workflows/commit/2f0631e006750100b7655780641783e994bd2ef6))
* **verifier:** test and recognize actual generated body evidence ([#3746](https://github.com/stranske/Workflows/issues/3746)) ([c3285c9](https://github.com/stranske/Workflows/commit/c3285c9cb82e45c53be563133169163b03053b20))

## [1.37.15](https://github.com/stranske/Workflows/compare/v1.37.14...v1.37.15) (2026-10-04)


### Bug Fixes

* **verifier:** preserve product nouns and literal summary destinations ([#3737](https://github.com/stranske/Workflows/issues/3737)) ([89c9d29](https://github.com/stranske/Workflows/commit/89c9d29cacd28f5214fc96c32a0cf2875288d3b4))

## [1.37.14](https://github.com/stranske/Workflows/compare/v1.37.13...v1.37.14) (2026-10-04)


### Bug Fixes

* **verifier:** close six final-review classification and Git-path gaps ([#3735](https://github.com/stranske/Workflows/issues/3735)) ([af6e20c](https://github.com/stranske/Workflows/commit/af6e20c1c4d28c3bfbeee93edc82f2b38d206613))

## [1.37.13](https://github.com/stranske/Workflows/compare/v1.37.12...v1.37.13) (2026-10-04)


### Bug Fixes

* **sync:** bridge disposition requests to cloud task transport ([#3731](https://github.com/stranske/Workflows/issues/3731)) ([be2c9a1](https://github.com/stranske/Workflows/commit/be2c9a1868502c6c05d2e91af8a620cabf15507c))

## [1.37.12](https://github.com/stranske/Workflows/compare/v1.37.11...v1.37.12) (2026-10-04)


### Bug Fixes

* **verifier:** preserve evidence channels and fitting diff text ([#3713](https://github.com/stranske/Workflows/issues/3713)) ([217a5c9](https://github.com/stranske/Workflows/commit/217a5c9d707ffb80bb73df54096e6d71fd5d4545))

## [1.37.11](https://github.com/stranske/Workflows/compare/v1.37.10...v1.37.11) (2026-10-03)


### Bug Fixes

* **sync:** preserve Orchestrator terminal merge guidance ([#3714](https://github.com/stranske/Workflows/issues/3714)) ([8e53edf](https://github.com/stranske/Workflows/commit/8e53edf1b0e61bc66c8f905fbdf99496c9875662))
* **verifier:** state prompt coverage and withhold PASS on omitted code ([#3701](https://github.com/stranske/Workflows/issues/3701)) ([#3703](https://github.com/stranske/Workflows/issues/3703)) ([0118af7](https://github.com/stranske/Workflows/commit/0118af7410b29371058f883d6fee75a4f849fbd8))

## [1.37.10](https://github.com/stranske/Workflows/compare/v1.37.9...v1.37.10) (2026-10-02)


### Bug Fixes

* **verifier:** bounded PR evidence retrieval ([#3700](https://github.com/stranske/Workflows/issues/3700)) ([7519d4c](https://github.com/stranske/Workflows/commit/7519d4c99142c1fcfd860b0d575cb4339964f868))

## [1.37.9](https://github.com/stranske/Workflows/compare/v1.37.8...v1.37.9) (2026-10-02)


### Bug Fixes

* preserve prefixed reasoning model policy in sync source ([#3704](https://github.com/stranske/Workflows/issues/3704)) ([6247494](https://github.com/stranske/Workflows/commit/62474944c35ae8a7759eba8fa54134d96279685d))

## [1.37.8](https://github.com/stranske/Workflows/compare/v1.37.7...v1.37.8) (2026-10-02)


### Bug Fixes

* align integration template Ruff pin with canonical version ([#3684](https://github.com/stranske/Workflows/issues/3684)) ([de0c7bf](https://github.com/stranske/Workflows/commit/de0c7bfc3e0eda12016e86d70fc949cd21197ce5))

## [1.37.7](https://github.com/stranske/Workflows/compare/v1.37.6...v1.37.7) (2026-10-02)


### Bug Fixes

* allow belt claim reclaim jobs to read pull requests ([#3679](https://github.com/stranske/Workflows/issues/3679)) ([fbce0f9](https://github.com/stranske/Workflows/commit/fbce0f94c41944281b0b0fd200b9690c001cef52))
* **contracts:** reject authority URIs in document-mirror mirror_root ([#3670](https://github.com/stranske/Workflows/issues/3670)) ([3c74d27](https://github.com/stranske/Workflows/commit/3c74d278815af35ccaacb540626f38e3aa9c217c))
* **keepalive:** fail closed on replay uncertainty ([#3678](https://github.com/stranske/Workflows/issues/3678)) ([127b368](https://github.com/stranske/Workflows/commit/127b368323bd841fb6eafd75fb1e90d3ec65c712))
* **keepalive:** make reporter replay fail closed ([#3654](https://github.com/stranske/Workflows/issues/3654)) ([446b932](https://github.com/stranske/Workflows/commit/446b932ff6973ac9d55e3da5bb16599134bb730b))

## [1.37.6](https://github.com/stranske/Workflows/compare/v1.37.5...v1.37.6) (2026-10-01)


### Bug Fixes

* provision priority labels from synced core source ([#3624](https://github.com/stranske/Workflows/issues/3624)) ([b7a1147](https://github.com/stranske/Workflows/commit/b7a1147aa9c1c092a9269f74a84862e73fbce9de))
* **workflows:** durable reporter replay and queue reconciliation ([#3650](https://github.com/stranske/Workflows/issues/3650)) ([88decc7](https://github.com/stranske/Workflows/commit/88decc7417b33f947e586afd13b76ff21cd76db4))

## [1.37.5](https://github.com/stranske/Workflows/compare/v1.37.4...v1.37.5) (2026-10-01)


### Bug Fixes

* **keepalive:** bind recovery markers to authority receipt owners ([#3639](https://github.com/stranske/Workflows/issues/3639)) ([e2923c8](https://github.com/stranske/Workflows/commit/e2923c81aa97c8daa8a8ccea384b6226b81fc096))

## [1.37.4](https://github.com/stranske/Workflows/compare/v1.37.3...v1.37.4) (2026-09-30)


### Bug Fixes

* **keepalive:** fence stale recovery reporters ([#3635](https://github.com/stranske/Workflows/issues/3635)) ([ff1fc18](https://github.com/stranske/Workflows/commit/ff1fc18cc503d2a5a6c098d7d22e8b30953898a0))
* **keepalive:** recover orphaned prepared authority ([#3628](https://github.com/stranske/Workflows/issues/3628)) ([89bc39d](https://github.com/stranske/Workflows/commit/89bc39dc215ca328db17cd2e3ef47a1848a140e5))
* **keepalive:** revalidate reopened authority retries ([#3638](https://github.com/stranske/Workflows/issues/3638)) ([1d2fd28](https://github.com/stranske/Workflows/commit/1d2fd28bc781f1fc8247672fd81e60195e82b414))
* **template:** include state_fingerprint in authority release sparse checkout ([#3636](https://github.com/stranske/Workflows/issues/3636)) ([029058f](https://github.com/stranske/Workflows/commit/029058f097c77320a2ee5af4a57bf6a4bce91e4d))

## [1.37.3](https://github.com/stranske/Workflows/compare/v1.37.2...v1.37.3) (2026-09-28)


### Bug Fixes

* **keepalive:** assert complete reporter predicate for all conclusions ([#3611](https://github.com/stranske/Workflows/issues/3611)) ([6bcc682](https://github.com/stranske/Workflows/commit/6bcc682cd19e78524d428cc31771fb74f6310a02))

## [1.37.2](https://github.com/stranske/Workflows/compare/v1.37.1...v1.37.2) (2026-09-28)


### Bug Fixes

* reconcile keepalive authority receipts using exact worker evidence ([#3601](https://github.com/stranske/Workflows/issues/3601)) ([43153ee](https://github.com/stranske/Workflows/commit/43153eec2d46863ca788896343b5c4a8f7212089))

## [1.37.1](https://github.com/stranske/Workflows/compare/v1.37.0...v1.37.1) (2026-09-27)


### Bug Fixes

* terminalize closed generated delivery handoffs ([#3572](https://github.com/stranske/Workflows/issues/3572)) ([3623c87](https://github.com/stranske/Workflows/commit/3623c87db4039adeaacd8d79c9967bbdf30dbd41))

## [1.37.0](https://github.com/stranske/Workflows/compare/v1.36.2...v1.37.0) (2026-09-27)


### Features

* **maint-77:** auto-dispatch evaluation pilot on catalog drift ([#3457](https://github.com/stranske/Workflows/issues/3457)) ([b4c0862](https://github.com/stranske/Workflows/commit/b4c0862874dea7ca4157c3e353f449f9be8387d6))


### Bug Fixes

* count checklist progress in keepalive debounce ([#3449](https://github.com/stranske/Workflows/issues/3449)) ([674a92f](https://github.com/stranske/Workflows/commit/674a92fdcca6643dd978c1fb9b88abb86a92e405))
* **keepalive:** complete sync-review paths for [#3496](https://github.com/stranske/Workflows/issues/3496) ([#3593](https://github.com/stranske/Workflows/issues/3593)) ([3262dbd](https://github.com/stranske/Workflows/commit/3262dbdc8c805a1f6fadcd072f8155c4b8e4b0c5))
* **keepalive:** upstream sync-review authority fixes for [#3496](https://github.com/stranske/Workflows/issues/3496) ([#3591](https://github.com/stranske/Workflows/issues/3591)) ([c5857d5](https://github.com/stranske/Workflows/commit/c5857d5e208759f5efa27bd5bbbaeeb8578196eb))
* reject boolean catalog timestamps ([#3448](https://github.com/stranske/Workflows/issues/3448)) ([13aa55d](https://github.com/stranske/Workflows/commit/13aa55dae298a9d5ce4d6414d384ca69c03d3ec9))
* **scripts:** ASCII delimiter guard for unquoted test_* tokens ([#3466](https://github.com/stranske/Workflows/issues/3466)) ([420f6ca](https://github.com/stranske/Workflows/commit/420f6ca0a6af078b7e780cb57a9b5b3699c1e155))
* **scripts:** belt scan rate-limit proxy metadata ([#3525](https://github.com/stranske/Workflows/issues/3525)) ([#3587](https://github.com/stranske/Workflows/issues/3587)) ([a8f1e45](https://github.com/stranske/Workflows/commit/a8f1e458014b1a296702ccfe1fd5b7093289e5b8))
* **scripts:** honor agent:auto beside concrete routing labels ([#3519](https://github.com/stranske/Workflows/issues/3519)) ([#3590](https://github.com/stranske/Workflows/issues/3590)) ([70eda54](https://github.com/stranske/Workflows/commit/70eda54e5b0b3dcfba8889cf1bdcd79ee26b1318))
* **sync:** continue partial checklist progress on unchanged heads ([#3582](https://github.com/stranske/Workflows/issues/3582)) ([40c4af4](https://github.com/stranske/Workflows/commit/40c4af4efe8748104d217536d7f91d87df151566))
* **sync:** keep runner progress returns mypy-compatible ([#3581](https://github.com/stranske/Workflows/issues/3581)) ([b633970](https://github.com/stranske/Workflows/commit/b633970db5a7409387c5a49ede37b3fff257c9ab))

## [1.36.2](https://github.com/stranske/Workflows/compare/v1.36.1...v1.36.2) (2026-09-24)


### Bug Fixes

* bootstrap consumer priority labels ([#3564](https://github.com/stranske/Workflows/issues/3564)) ([8d1cc91](https://github.com/stranske/Workflows/commit/8d1cc9143ca6f4ace0c2da25c783a16cdb7a9a89))
* contain forced consumer test cleanup ([#3570](https://github.com/stranske/Workflows/issues/3570)) ([fcfab45](https://github.com/stranske/Workflows/commit/fcfab45c20890f2ae5cc02822c9c4bc73830014d))
* make auto-pilot formatter failure recoverable ([#3563](https://github.com/stranske/Workflows/issues/3563)) ([8553bbe](https://github.com/stranske/Workflows/commit/8553bbe4fcabf459b30039ac10045c06d8295b10))
* refresh behind dev-tool deliveries through Maint 52 ([#3569](https://github.com/stranske/Workflows/issues/3569)) ([0d9a70c](https://github.com/stranske/Workflows/commit/0d9a70ca1089eaaa35274d609c9355b71e4a2b79))
* request reviewer reassessment through Maint 71 ([#3567](https://github.com/stranske/Workflows/issues/3567)) ([ceb8a11](https://github.com/stranske/Workflows/commit/ceb8a1179ff6e83c1eae912544cac65d7710bf24))
* scope verifier diffs to merged PRs ([#3562](https://github.com/stranske/Workflows/issues/3562)) ([05d1d4f](https://github.com/stranske/Workflows/commit/05d1d4fc109359738bb031ea6325703768a2c734))

## [1.36.1](https://github.com/stranske/Workflows/compare/v1.36.0...v1.36.1) (2026-09-24)


### Bug Fixes

* isolate recurring corpus harvest provenance ([#3553](https://github.com/stranske/Workflows/issues/3553)) ([78d60aa](https://github.com/stranske/Workflows/commit/78d60aab05d3c08597928c37aca5a3b44d31ffab))
* **repo-review:** guard self-review sync provenance ([#3554](https://github.com/stranske/Workflows/issues/3554)) ([b4529ca](https://github.com/stranske/Workflows/commit/b4529ca14b2c61603f5edc674827a46bbbe1caed))
* restore belt ready queue selection ([#3552](https://github.com/stranske/Workflows/issues/3552)) ([f0fcb0c](https://github.com/stranske/Workflows/commit/f0fcb0c8c3eae57fb67e8c05d1a45887f1864f34))
* **sync:** reject source label lookalikes ([#3559](https://github.com/stranske/Workflows/issues/3559)) ([ecb2dea](https://github.com/stranske/Workflows/commit/ecb2dea7f0ef0a1fed04704696171a2f7db0cb1c))

## [1.36.0](https://github.com/stranske/Workflows/compare/v1.35.2...v1.36.0) (2026-09-24)


### Features

* **backplane:** enforce Inv-Man emitted evidence closure in canonical gate ([#3526](https://github.com/stranske/Workflows/issues/3526)) ([d6f3cc4](https://github.com/stranske/Workflows/commit/d6f3cc4ee898f895a5c6cbe770d18deb6dc6049b))
* reclaim stale in-progress belt claims after timeout ([#3405](https://github.com/stranske/Workflows/issues/3405)) ([afdec59](https://github.com/stranske/Workflows/commit/afdec59c06cc9d91897f1666611ddd860f7d35fb))


### Bug Fixes

* **belt:** require completion evidence for ledger tasks ([#3391](https://github.com/stranske/Workflows/issues/3391)) ([febf411](https://github.com/stranske/Workflows/commit/febf4119d26a0efad22e115081963bec598e0fa5))
* **contracts:** keep manifest references inside the run directory ([#3541](https://github.com/stranske/Workflows/issues/3541)) ([d4ce77a](https://github.com/stranske/Workflows/commit/d4ce77aefb746eddce3dec9909c7ff7466c1d763))
* **contracts:** redact standalone evidence errors and scale duplicate checks ([#3542](https://github.com/stranske/Workflows/issues/3542)) ([b31ea84](https://github.com/stranske/Workflows/commit/b31ea84f84dc5390fba298bce5b4f055876aec32))
* **contracts:** require HTTPS mirror resolver links ([#3547](https://github.com/stranske/Workflows/issues/3547)) ([f12819c](https://github.com/stranske/Workflows/commit/f12819c1310ebeaffb5bedbe260656d87fad66e8))
* **gate:** retire obsolete spoofable assertion exception ([#3540](https://github.com/stranske/Workflows/issues/3540)) ([3425649](https://github.com/stranske/Workflows/commit/342564948ad14fd6fce0ff13536ab7a0ed77831d))
* initiate exact-head review before sync settlement ([#3531](https://github.com/stranske/Workflows/issues/3531)) ([cdd1f5f](https://github.com/stranske/Workflows/commit/cdd1f5f123750dbb1bd0277650a05c9a086ccae6))
* keep Maint 71 review reads alive when owner GraphQL quota is exhausted ([#3530](https://github.com/stranske/Workflows/issues/3530)) ([fccf1c6](https://github.com/stranske/Workflows/commit/fccf1c6aa3510fa75fbe7efe1a8f4a3a4538b722))
* **keepalive:** retry same-receipt authority confirmation ([#3537](https://github.com/stranske/Workflows/issues/3537)) ([3faaef9](https://github.com/stranske/Workflows/commit/3faaef923b4107812cc4c8fb113f6365c1f11bb8))
* **maint71:** require reviewer request for legacy sealed canaries ([#3535](https://github.com/stranske/Workflows/issues/3535)) ([6c36a71](https://github.com/stranske/Workflows/commit/6c36a716b46b1ac1f499ba70f907b438f1c0351c))
* **runner:** preserve full-width comment IDs in authority cursor ([#3536](https://github.com/stranske/Workflows/issues/3536)) ([c7f0544](https://github.com/stranske/Workflows/commit/c7f0544654613d9fa8f92f6d3f84a16eeff325e1))
* **runner:** query full-width issue comment IDs alone ([#3551](https://github.com/stranske/Workflows/issues/3551)) ([0165a52](https://github.com/stranske/Workflows/commit/0165a52124a0bc465e078b95de5f22bedc29da5c))
* **sync:** co-deliver packaged evidence schemas to owning consumers ([#3529](https://github.com/stranske/Workflows/issues/3529)) ([37a83f2](https://github.com/stranske/Workflows/commit/37a83f28367428cabd2820fc3d0331d62cc9d26c))
* **sync:** restore deliberate-break Ruff lint in consumers ([#3548](https://github.com/stranske/Workflows/issues/3548)) ([e0c4b8d](https://github.com/stranske/Workflows/commit/e0c4b8d7e61c520fd2439bc513b3ad23e139ec42))
* **tokens:** account GraphQL reads against GraphQL quota ([#3545](https://github.com/stranske/Workflows/issues/3545)) ([1081781](https://github.com/stranske/Workflows/commit/10817810036f8bf3a30c30c8ad4e6a45173b844b))

## [1.35.2](https://github.com/stranske/Workflows/compare/v1.35.1...v1.35.2) (2026-09-23)


### Bug Fixes

* eliminate shallow history from stable sync delivery ([0618192](https://github.com/stranske/Workflows/commit/0618192c8f16df6ee1534ef32b2f9bbcac9c287d))

## [1.35.1](https://github.com/stranske/Workflows/compare/v1.35.0...v1.35.1) (2026-09-23)


### Bug Fixes

* avoid shallow fetch race during sync promotion ([3469e72](https://github.com/stranske/Workflows/commit/3469e72bc7c280fd40abc1cb73255712d8701e52))
* **dev-sync:** fail closed for legacy package metadata ([6914f65](https://github.com/stranske/Workflows/commit/6914f65c533cd6d0ceac70f73098181a92997c71))
* **dev-sync:** preserve tool-only pyproject consumers ([c57bc13](https://github.com/stranske/Workflows/commit/c57bc13c2ecf0c1b4ae6d0ff54d6aa33794b46c7))
* **dev-sync:** preserve tool-only pyproject consumers ([fc14beb](https://github.com/stranske/Workflows/commit/fc14bebabdcc37261e42c6dcbed3c69702073ddb))
* **dev-tools:** authorize canonical PyPI source proposals ([#3514](https://github.com/stranske/Workflows/issues/3514)) ([1204568](https://github.com/stranske/Workflows/commit/1204568ea7e37d1909e9234376987ffafcde7f57))
* **embeddings:** preserve blank input positions ([ced77b5](https://github.com/stranske/Workflows/commit/ced77b52b224c4feae554e76fb4ffb537f3d4ddf))
* **runner:** isolate completion writes with reservation receipts ([c9c47cc](https://github.com/stranske/Workflows/commit/c9c47cc51093649f54d921c8a97b9722058cb065))
* **sync:** restore consumer mypy compatibility ([f0b58fc](https://github.com/stranske/Workflows/commit/f0b58fc914fef3646ae4ad82ac3b28206403208e))
* **sync:** restore consumer mypy compatibility ([231aa64](https://github.com/stranske/Workflows/commit/231aa6423cc78553725778cf7e1c8a42925710cb))
* **triage:** distribute resolvable CI playbook links ([#3475](https://github.com/stranske/Workflows/issues/3475)) ([0f939e4](https://github.com/stranske/Workflows/commit/0f939e47dcdbb27043297767aa13f33606b919b3))

## [1.35.0](https://github.com/stranske/Workflows/compare/v1.34.0...v1.35.0) (2026-09-22)


### Features

* **contracts:** add manifest-managed target work environment contract ([#3370](https://github.com/stranske/Workflows/issues/3370)) ([688a983](https://github.com/stranske/Workflows/commit/688a9835467da23dc77b209ea2e183b59f4a8856))
* **contracts:** manifest CSV export slice for output-substrate/v1 ([#3375](https://github.com/stranske/Workflows/issues/3375)) ([#3509](https://github.com/stranske/Workflows/issues/3509)) ([a999566](https://github.com/stranske/Workflows/commit/a9995662759958ac709a18729c9e0733e1f1fa0a))


### Bug Fixes

* **verifier:** preserve confidence threshold precision ([8c0f904](https://github.com/stranske/Workflows/commit/8c0f90400d44d706e1061287fdca48fd7946a347))
* **verifier:** reject nonfinite confidence values ([e528fb6](https://github.com/stranske/Workflows/commit/e528fb621f558d956bdaeda2560bb6e277bef76c))

## [1.34.0](https://github.com/stranske/Workflows/compare/v1.33.2...v1.34.0) (2026-09-22)


### Features

* **contracts:** define document identity for evidence objects ([#3506](https://github.com/stranske/Workflows/issues/3506)) ([75d7d76](https://github.com/stranske/Workflows/commit/75d7d762971c04ab51011d8d6a9fb21ee39bdf5c))

## [1.33.2](https://github.com/stranske/Workflows/compare/v1.33.1...v1.33.2) (2026-09-22)


### Bug Fixes

* **deliberate-break:** one-for-one assertion replacement and PR-body source ([#3502](https://github.com/stranske/Workflows/issues/3502)) ([0c2c5e3](https://github.com/stranske/Workflows/commit/0c2c5e3881e062501c5202e9e59da773d8e880a6))

## [1.33.1](https://github.com/stranske/Workflows/compare/v1.33.0...v1.33.1) (2026-09-22)


### Bug Fixes

* **keepalive:** close authority challenge review gaps ([#3497](https://github.com/stranske/Workflows/issues/3497)) ([8b6401c](https://github.com/stranske/Workflows/commit/8b6401c73c373f30bc56aeaeb4af214b9617ef4d))
* **runner:** preserve authority storage narrowing ([#3500](https://github.com/stranske/Workflows/issues/3500)) ([048c5ff](https://github.com/stranske/Workflows/commit/048c5ffdacc5144af7e042c436161d026a36cb2f))
* **sync:** carry contract schemas with validator deliveries ([#3487](https://github.com/stranske/Workflows/issues/3487)) ([dad32e3](https://github.com/stranske/Workflows/commit/dad32e3245f6b62c69f8ad840595e612dfa43b01))
* **sync:** guard stable delta rotations from dropped payloads ([#3488](https://github.com/stranske/Workflows/issues/3488)) ([18b4145](https://github.com/stranske/Workflows/commit/18b41459aee43acf526d7b9ff526e5f7e46c6c22))
* **sync:** isolate named deliberate-break pytest options ([#3478](https://github.com/stranske/Workflows/issues/3478)) ([c1e00bc](https://github.com/stranske/Workflows/commit/c1e00bcc34b60e2c08626c02be750cb98762f0f2))

## [1.33.0](https://github.com/stranske/Workflows/compare/v1.32.6...v1.33.0) (2026-09-20)


### Features

* **contracts:** add document mirror catalogs and validation ([#3373](https://github.com/stranske/Workflows/issues/3373)) ([f68bad8](https://github.com/stranske/Workflows/commit/f68bad8067f2bd13bd147ff649f139878fcab9d4))
* **contracts:** add mosaic-core records and manifest kinds ([#3467](https://github.com/stranske/Workflows/issues/3467)) ([1699ca1](https://github.com/stranske/Workflows/commit/1699ca1b427d2bea401c4b9fa7344be5975c95a8))
* **contracts:** define output substrate and validate consumer ingest ([#3468](https://github.com/stranske/Workflows/issues/3468)) ([c9994cc](https://github.com/stranske/Workflows/commit/c9994cc9720631f1fa9bb597e9c7f7ad40ef0c1d))


### Bug Fixes

* **autofix:** count per-attempt Gate failures and gate escalation on real failing jobs ([#3434](https://github.com/stranske/Workflows/issues/3434)) ([3e1d15c](https://github.com/stranske/Workflows/commit/3e1d15ca52bf9fde9437a6706f4cf888f52b6341))
* **contracts:** discover every bundled schema in self-smoke and map capability-bundle/v1 ([ac363e4](https://github.com/stranske/Workflows/commit/ac363e4359515563d333942a69d7df07bac281dc))
* **contracts:** discover every bundled schema in self-smoke and map capability-bundle/v1 ([b4e9756](https://github.com/stranske/Workflows/commit/b4e9756d96508df4fb9ee60f347e6552cf68d941))
* **contracts:** discover every bundled schema in self-smoke and map capability-bundle/v1 ([#3460](https://github.com/stranske/Workflows/issues/3460)) ([ac363e4](https://github.com/stranske/Workflows/commit/ac363e4359515563d333942a69d7df07bac281dc))
* **corpus:** preserve verified decisions and promotion evidence ([#3442](https://github.com/stranske/Workflows/issues/3442)) ([9a16cbf](https://github.com/stranske/Workflows/commit/9a16cbf4f93a9366cdc2a0ab30fa2d01c977abbc))
* **dedup:** handle non-finite similarity scores ([#3453](https://github.com/stranske/Workflows/issues/3453)) ([7b9d5e5](https://github.com/stranske/Workflows/commit/7b9d5e54414babbbee1991906fd8c43fa4281367))
* **delegation:** return delegationSource on every decideNextAgent path ([#3346](https://github.com/stranske/Workflows/issues/3346)) ([a0e4a8a](https://github.com/stranske/Workflows/commit/a0e4a8a03d0794a2fcbb480ab4f38fbb3d0df697))
* **deps:** refresh vendored glob security releases ([#3479](https://github.com/stranske/Workflows/issues/3479)) ([f135af0](https://github.com/stranske/Workflows/commit/f135af0f70c30a2a08667eb879f0058a2ae4ef69))
* **gate-followups:** avoid success notice after unauthorized wakeup skip ([e7e3057](https://github.com/stranske/Workflows/commit/e7e3057f3e9c40299d5861f14611a49a6e37a65e))
* **gate-followups:** grammar and document template-only wakeup path ([#3364](https://github.com/stranske/Workflows/issues/3364)) ([87941a7](https://github.com/stranske/Workflows/commit/87941a7a32c2696145636fa5e9a51a340766965c))
* **gate-followups:** swallow unauthorized generated-delivery wakeup ([#3364](https://github.com/stranske/Workflows/issues/3364)) ([62f175f](https://github.com/stranske/Workflows/commit/62f175f73eb6db0803a10fe68f0aeee2234e2fb1))
* **gate-followups:** swallow unauthorized generated-delivery wakeup (closes [#3364](https://github.com/stranske/Workflows/issues/3364)) ([142338c](https://github.com/stranske/Workflows/commit/142338c1d2e82345c7dced7e491e337afa95ec86))
* **gate-followups:** swallow unauthorized generated-delivery wakeup (closes [#3364](https://github.com/stranske/Workflows/issues/3364)) ([142338c](https://github.com/stranske/Workflows/commit/142338c1d2e82345c7dced7e491e337afa95ec86))
* **gate:** identify installed project from pip report ([#3480](https://github.com/stranske/Workflows/issues/3480)) ([3ed8bc0](https://github.com/stranske/Workflows/commit/3ed8bc0a6dbe41d961ba28cf15bf94a54f4679d1))
* **gate:** install the project before the deliberate-break check ([#3464](https://github.com/stranske/Workflows/issues/3464)) ([5ef1f72](https://github.com/stranske/Workflows/commit/5ef1f72907e90b6a838a10b68ac047455ebd3914))
* **keepalive:** count visible tasks outside generated summaries ([#3441](https://github.com/stranske/Workflows/issues/3441)) ([4da3c74](https://github.com/stranske/Workflows/commit/4da3c7426ce55a2147eafdee306d3c71e0078de1))
* **keepalive:** reserve signed challenge attempts before dispatch ([#3477](https://github.com/stranske/Workflows/issues/3477)) ([2a09ba1](https://github.com/stranske/Workflows/commit/2a09ba145b9f0439e96c9e8417ef8c409222776b))
* **pr-meta:** stop metadata status self-observation ([#3451](https://github.com/stranske/Workflows/issues/3451)) ([c856128](https://github.com/stranske/Workflows/commit/c8561288b546c9ab6beb3d318336b7b30c36d8d0))
* resolve CI failures ([b08a3b2](https://github.com/stranske/Workflows/commit/b08a3b2ea1864d4ba797f92cd0751c11570204ba))
* **runner:** fence stale completions and preserve retry state ([b0e1045](https://github.com/stranske/Workflows/commit/b0e1045e8cf13f6bf9223ce773ee45203fc8d026))
* **runner:** fence stale completions and retain retry state ([71dd819](https://github.com/stranske/Workflows/commit/71dd8196dac92742ca77e2b5fd35218e90318a1e))
* **runner:** log safe completion storage diagnostics ([98abc71](https://github.com/stranske/Workflows/commit/98abc71a5dc72887fe02352a871c9b8beebcd51e))
* **runner:** narrow optional completion state for consumer mypy ([3706dc2](https://github.com/stranske/Workflows/commit/3706dc2fd51b77e87902ddfe508f06b81b83e8fc))
* **runner:** propagate denied repository-variable writes ([#3476](https://github.com/stranske/Workflows/issues/3476)) ([4c49e65](https://github.com/stranske/Workflows/commit/4c49e654e7127310812983aed415e5a1e432638b))
* **runner:** require authoritative completion storage ([42c2080](https://github.com/stranske/Workflows/commit/42c2080e7ed93911b562b3e08ee1c677cd139e01))
* **runner:** require authoritative reservations before dispatch ([#3470](https://github.com/stranske/Workflows/issues/3470)) ([190eafe](https://github.com/stranske/Workflows/commit/190eafedb0d2174f427211d8679cd02d399605ac))
* **runner:** retain productive head-change completion contract ([60fc90c](https://github.com/stranske/Workflows/commit/60fc90ca32dae25fb9be96c67a7ed7813211ae88))
* **scripts:** correct unquoted test-name boundary in deliberate-break parser ([#3348](https://github.com/stranske/Workflows/issues/3348)) ([a8335dc](https://github.com/stranske/Workflows/commit/a8335dc29ebc7798fe67649f3136b5d07e11a182))
* **scripts:** map the `docx` import to python-docx in the shared dependency checker ([#3462](https://github.com/stranske/Workflows/issues/3462)) ([6e00279](https://github.com/stranske/Workflows/commit/6e00279d2ab8e7f1a600b32647a7d86d86c5e777))
* **sync:** address canary review findings in source ([#3486](https://github.com/stranske/Workflows/issues/3486)) ([fb2a8fc](https://github.com/stranske/Workflows/commit/fb2a8fc914fabc3608478d0192332893668f5f93))
* **verifier:** prefer scoped App token for follow-up issues ([#3490](https://github.com/stranske/Workflows/issues/3490)) ([4996ceb](https://github.com/stranske/Workflows/commit/4996ceb863a70c5a9ab48c783f8907635215f0e4))

## [1.32.6](https://github.com/stranske/Workflows/compare/v1.32.5...v1.32.6) (2026-09-14)


### Bug Fixes

* **catalog:** discover GitHub models from every publisher ([#3432](https://github.com/stranske/Workflows/issues/3432)) ([5740e81](https://github.com/stranske/Workflows/commit/5740e81cabc3fe436cd6da476a567ba0b0e88f71))
* **codex:** repair the Linux sandbox so keepalive runs can execute commands ([#3439](https://github.com/stranske/Workflows/issues/3439)) ([2b2bfd6](https://github.com/stranske/Workflows/commit/2b2bfd6754c608ca2d6b23169f77671990e97e5b))
* **deps:** align canonical Ruff pins at 0.16.7 ([#3426](https://github.com/stranske/Workflows/issues/3426)) ([569875f](https://github.com/stranske/Workflows/commit/569875fea7d2956d35c45ff83766b65e47bfb23a))
* **keepalive:** expire the unproductive retry allowance into a cooldown, not a latch ([#3440](https://github.com/stranske/Workflows/issues/3440)) ([a5908e2](https://github.com/stranske/Workflows/commit/a5908e2624eefd374d7582bbd600186a51ab54fe))
* **keepalive:** stop the dispatch debounce latching on a zero-output run ([#3436](https://github.com/stranske/Workflows/issues/3436)) ([f65449d](https://github.com/stranske/Workflows/commit/f65449d1d1b0074bb169792f30680fd47073762c))

## [1.32.5](https://github.com/stranske/Workflows/compare/v1.32.4...v1.32.5) (2026-09-12)


### Bug Fixes

* **autofix:** skip delivery when eligible staging is empty ([#3420](https://github.com/stranske/Workflows/issues/3420)) ([55075a2](https://github.com/stranske/Workflows/commit/55075a2be16576012c69e5ef88e8c2c520d6ad60))

## [1.32.4](https://github.com/stranske/Workflows/compare/v1.32.3...v1.32.4) (2026-09-08)


### Bug Fixes

* **sync:** distinguish missing active PR from missing delivery record ([#3415](https://github.com/stranske/Workflows/issues/3415)) ([1f269cd](https://github.com/stranske/Workflows/commit/1f269cd20716e0ebb4ddd54c0923be9d44a8d5f1))

## [1.32.3](https://github.com/stranske/Workflows/compare/v1.32.2...v1.32.3) (2026-09-08)


### Bug Fixes

* **agents:** recognize bare coderabbit login (orphan-branch sweep) ([#3404](https://github.com/stranske/Workflows/issues/3404)) ([53b60fb](https://github.com/stranske/Workflows/commit/53b60fbd2d6e18b038c336515b44d8ad45211fba))
* **sync:** bind generated PR source context ([#3275](https://github.com/stranske/Workflows/issues/3275)) ([8031208](https://github.com/stranske/Workflows/commit/80312081ff6d4822b15dd2d944b9b34c0d791f94))

## [1.32.2](https://github.com/stranske/Workflows/compare/v1.32.1...v1.32.2) (2026-09-06)


### Bug Fixes

* **gate:** survive a fork PR's read-only token when writing the Gate status ([#3398](https://github.com/stranske/Workflows/issues/3398)) ([4ac3653](https://github.com/stranske/Workflows/commit/4ac3653868ae5e8c6f843495f2d656343e99c651))

## [1.32.1](https://github.com/stranske/Workflows/compare/v1.32.0...v1.32.1) (2026-09-05)


### Bug Fixes

* **repo-review:** refresh inputs during head restart ([a6420f2](https://github.com/stranske/Workflows/commit/a6420f2fd6bd19141cf68a0e824686f8c9ec8ca5))
* **repo-review:** restart repo analysis on head drift ([fb4f4f9](https://github.com/stranske/Workflows/commit/fb4f4f9073dec7ab50686864cf627332de985d1b))
* **repo-review:** restart repo analysis on head drift ([4b7ae30](https://github.com/stranske/Workflows/commit/4b7ae30a5ee6bd8ccbc22b4f7c9ff1f9678ed239))

## [1.32.0](https://github.com/stranske/Workflows/compare/v1.31.0...v1.32.0) (2026-09-05)


### Features

* **contracts:** add tracked-variable schema and offline validation ([#3383](https://github.com/stranske/Workflows/issues/3383)) ([ee5a12c](https://github.com/stranske/Workflows/commit/ee5a12cdd41ce9074b03a09aeb7d5a38328b8096))


### Bug Fixes

* **keepalive:** skip push-triggered Gate runs ([#3366](https://github.com/stranske/Workflows/issues/3366)) ([c9d3004](https://github.com/stranske/Workflows/commit/c9d300491542ef29ca6b03616a4de0044ad45db8))
* pin Astra trial runner to reachable merged source ([#3386](https://github.com/stranske/Workflows/issues/3386)) ([913e262](https://github.com/stranske/Workflows/commit/913e2625bdc471de84addea5b4cc8dfefca1c78a))
* **repo-review:** fail closed on exhausted repairs ([#3357](https://github.com/stranske/Workflows/issues/3357)) ([5eddcaf](https://github.com/stranske/Workflows/commit/5eddcaf840560b788d56800984b470436f1da1a3))
* **repo-review:** fail closed on incomplete docs drift ([#3395](https://github.com/stranske/Workflows/issues/3395)) ([608b91e](https://github.com/stranske/Workflows/commit/608b91e5781a0acacf1ecc0312299fa6e99b29dc))
* **repo-review:** track artifact progress in heartbeats ([#3360](https://github.com/stranske/Workflows/issues/3360)) ([7b81e80](https://github.com/stranske/Workflows/commit/7b81e806816bc397ddff04cfa38c2f1a790a09b8))
* **sync:** clear stale ready label before delivery review ([#3388](https://github.com/stranske/Workflows/issues/3388)) ([f88d7fc](https://github.com/stranske/Workflows/commit/f88d7fc5f6ce6f78c64d0341eaea7dbe9aa78c19))
* **sync:** preserve current Claude review action pin ([#3393](https://github.com/stranske/Workflows/issues/3393)) ([9fb8cfb](https://github.com/stranske/Workflows/commit/9fb8cfbb2c25098f8771c844064884b28f64e1d7))
* **sync:** preserve deliveries owned by another campaign ([#3382](https://github.com/stranske/Workflows/issues/3382)) ([72be6db](https://github.com/stranske/Workflows/commit/72be6db44dd81a7eb8bdaeaf5437a00d1bd5f221))

## [1.31.0](https://github.com/stranske/Workflows/compare/v1.30.12...v1.31.0) (2026-09-04)


### Features

* route weights fail-open with delegation_source env routing ([#3335](https://github.com/stranske/Workflows/issues/3335)) ([ca5d91d](https://github.com/stranske/Workflows/commit/ca5d91dd675c8cd30066e6a5d5ed20e445855a62))


### Bug Fixes

* **coverage-guard:** the recovery comment reports the threshold it recovered to ([#3337](https://github.com/stranske/Workflows/issues/3337)) ([bb0ece0](https://github.com/stranske/Workflows/commit/bb0ece0cf2513eb22504fd9796cdddfb77c3cf10))
* **coverage:** preserve configured workflow probes ([#3327](https://github.com/stranske/Workflows/issues/3327)) ([a245138](https://github.com/stranske/Workflows/commit/a245138a5a07f02e725440d20bd87d715845e81e))
* **delegation:** honor task-keyed route-weight reserves on static fallback ([#3332](https://github.com/stranske/Workflows/issues/3332)) ([6470700](https://github.com/stranske/Workflows/commit/647070092a08d52be80da1b809ae239aa0c9e088))
* **keepalive:** avoid non-actionable runner allocation ([#3341](https://github.com/stranske/Workflows/issues/3341)) ([cfd28de](https://github.com/stranske/Workflows/commit/cfd28de662ab341fbc4d1e4a1db622930451adb1))
* **llm:** resolve explicit provider model defaults ([#3338](https://github.com/stranske/Workflows/issues/3338)) ([8714fb9](https://github.com/stranske/Workflows/commit/8714fb96e5e6c4aa00e7d4285312ec299602d988))
* **review:** collect GitHub Copilot reviewer threads ([#3353](https://github.com/stranske/Workflows/issues/3353)) ([0c8bf2d](https://github.com/stranske/Workflows/commit/0c8bf2d4a59c539c0cc6f327d75cadc227eb2280))
* **sync:** derive review bot identities from policy ([#3325](https://github.com/stranske/Workflows/issues/3325)) ([72d0303](https://github.com/stranske/Workflows/commit/72d0303ae3ca613b8d3d27951412ec43037c1ace))
* **tools:** require a path boundary in codex log analyzer's _first_matching_file suffix check ([#3319](https://github.com/stranske/Workflows/issues/3319)) ([41fad50](https://github.com/stranske/Workflows/commit/41fad50e659a222c693e49372bcb15f40ec4ecb1))
* **tools:** require a path boundary in codex log analyzer's exact-file-match suffix check ([#3318](https://github.com/stranske/Workflows/issues/3318)) ([c23b786](https://github.com/stranske/Workflows/commit/c23b7866774f0f65fe215fe6bd7d87da5ac01eff))

## [1.30.12](https://github.com/stranske/Workflows/compare/v1.30.11...v1.30.12) (2026-09-02)


### Bug Fixes

* **coverage:** recover breach issue within warning allowance ([cc345a9](https://github.com/stranske/Workflows/commit/cc345a97d9377ebc1c9316870270c7e2f2f986a7))
* exclude issue-triggered runs from optimizer retries ([#3308](https://github.com/stranske/Workflows/issues/3308)) ([859191f](https://github.com/stranske/Workflows/commit/859191f93f83d2200f96b9a9e6eaa2446934964f))
* **metrics:** harden dashboard parsing with complete branch coverage ([#3317](https://github.com/stranske/Workflows/issues/3317)) ([7c10e68](https://github.com/stranske/Workflows/commit/7c10e6835f927971d89163e4b85f14429daddd44))
* **metrics:** keep issue-pattern corpus counts trustworthy ([#3314](https://github.com/stranske/Workflows/issues/3314)) ([ec6e724](https://github.com/stranske/Workflows/commit/ec6e724b9108e562a9d043123f6279386b51f3dc)), closes [#3312](https://github.com/stranske/Workflows/issues/3312)
* **metrics:** reject overflowing and partial token samples ([#3312](https://github.com/stranske/Workflows/issues/3312)) ([94196ca](https://github.com/stranske/Workflows/commit/94196ca22043b63c1255540b1aa1b9486211a0e3))

## [1.30.11](https://github.com/stranske/Workflows/compare/v1.30.10...v1.30.11) (2026-08-31)


### Bug Fixes

* harden issue auto-label matching ([4fde8af](https://github.com/stranske/Workflows/commit/4fde8af828aeae519114f211864ab947213c55b5))
* **issue-bridge:** prevent empty-diff bootstrap poison-pill loop ([#3295](https://github.com/stranske/Workflows/issues/3295)) ([c106b57](https://github.com/stranske/Workflows/commit/c106b57690ab89d4b353dd32f2d254aed9d382e6))

## [1.30.10](https://github.com/stranske/Workflows/compare/v1.30.9...v1.30.10) (2026-08-31)


### Bug Fixes

* **agents:** make format guard lint-aware ([#3289](https://github.com/stranske/Workflows/issues/3289)) ([f7d1440](https://github.com/stranske/Workflows/commit/f7d1440e497ece87a4eedf1f6f3ddac853b48bba))
* **coverage-guard:** find the report inside the artifact instead of guessing its path ([#3277](https://github.com/stranske/Workflows/issues/3277)) ([822a526](https://github.com/stranske/Workflows/commit/822a526fc15420793312e73ed89f341cff440499))
* **health:** monitor consumer metrics trackers ([#3276](https://github.com/stranske/Workflows/issues/3276)) ([0768104](https://github.com/stranske/Workflows/commit/076810479b5d3cf75ba8faf1920d135004f9ece1))
* **manifest:** [#3275](https://github.com/stranske/Workflows/issues/3275) is closed, and these skip entries are what closed it ([#3283](https://github.com/stranske/Workflows/issues/3283)) ([fa78f7f](https://github.com/stranske/Workflows/commit/fa78f7f55699d54cea417c909409d545e6053fc7))
* resume prepared delivery handoffs ([#3293](https://github.com/stranske/Workflows/issues/3293)) ([e9289e9](https://github.com/stranske/Workflows/commit/e9289e95cebbe9fe6f9a10e81fa342567f85cd8a))
* **sync:** hold legacy PRs before stable delivery ([#3278](https://github.com/stranske/Workflows/issues/3278)) ([8e47a45](https://github.com/stranske/Workflows/commit/8e47a450110e08a4f5252f9656a554241be2d218))
* **sync:** protect Fine-Art-Archive AGENTS.md/CLAUDE.md from overwrite-sync ([#3275](https://github.com/stranske/Workflows/issues/3275)) ([57ed5e6](https://github.com/stranske/Workflows/commit/57ed5e61307cd02b9a05622988da0c746ec36b69))

## [1.30.9](https://github.com/stranske/Workflows/compare/v1.30.8...v1.30.9) (2026-08-30)


### Bug Fixes

* **api:** bind heavy jobs to the checked credential pool ([#3273](https://github.com/stranske/Workflows/issues/3273)) ([22b0591](https://github.com/stranske/Workflows/commit/22b05912a332ad0ae5727e2dc037cb1e585d351d))
* **coverage-guard:** the payload artifact has a matrix suffix, so an exact-name list never matched it ([b0236a1](https://github.com/stranske/Workflows/commit/b0236a190a69ae2eb8b899ad43274d7bacff670d))
* **coverage-guard:** which workflow carries a repo's coverage is a per-repo fact, not a constant ([#3270](https://github.com/stranske/Workflows/issues/3270)) ([1fc9cab](https://github.com/stranske/Workflows/commit/1fc9caba04579c7a4cf35dc070ad7cbde63763f9))

## [1.30.8](https://github.com/stranske/Workflows/compare/v1.30.7...v1.30.8) (2026-08-26)


### Bug Fixes

* **api:** circuit-break exhausted GitHub requests ([#3266](https://github.com/stranske/Workflows/issues/3266)) ([df6a796](https://github.com/stranske/Workflows/commit/df6a796a3b7af92d3f3726463645eb22522691e4))
* **coverage:** honor configured warning drop ([9e65213](https://github.com/stranske/Workflows/commit/9e6521368a7ec42b2f9424880263d89a7cffdd68)), closes [#3262](https://github.com/stranske/Workflows/issues/3262)
* **coverage:** preserve hotspot helper API ([2ca9251](https://github.com/stranske/Workflows/commit/2ca9251a5e17a7e69e5f41e2d439aa8b189d8927))
* **coverage:** preserve hotspot helper API ([ce151bf](https://github.com/stranske/Workflows/commit/ce151bf876e138aae58861c9b9d508b1e683426e))
* **coverage:** recognize gate coverage payload filename ([52c5b27](https://github.com/stranske/Workflows/commit/52c5b275c1a70e25b24e0451ac44f11bef7acae1))

## [1.30.7](https://github.com/stranske/Workflows/compare/v1.30.6...v1.30.7) (2026-08-25)


### Bug Fixes

* **coverage:** require trend artifact for guard runs ([#3258](https://github.com/stranske/Workflows/issues/3258)) ([ac13627](https://github.com/stranske/Workflows/commit/ac1362752fb27979bdc87577a0c2f423b9d4889e))
* **health:** bound required-step liveness probes ([#3256](https://github.com/stranske/Workflows/issues/3256)) ([5ba3910](https://github.com/stranske/Workflows/commit/5ba391025f8dfb9873cc417a62461f0cf807d8b6))

## [1.30.6](https://github.com/stranske/Workflows/compare/v1.30.5...v1.30.6) (2026-08-25)


### Bug Fixes

* **agent-runs:** gate the editable install on a DECLARED distribution, not on pyproject.toml existing ([#3245](https://github.com/stranske/Workflows/issues/3245)) ([945b44f](https://github.com/stranske/Workflows/commit/945b44f19140cca9c96064e34a919b77e59a0bdb))
* **ci:** don't pass a new flag to the OLD script copy consumers still have ([#3253](https://github.com/stranske/Workflows/issues/3253)) ([1e354f8](https://github.com/stranske/Workflows/commit/1e354f8fd74126774778a8840a7981d441894e1d))
* **coverage-guard:** the monitor has never once executed — three independent reasons, all silent ([#3252](https://github.com/stranske/Workflows/issues/3252)) ([fa3f996](https://github.com/stranske/Workflows/commit/fa3f996b9f376ecf0a49d7bb701309f528b4a30e))
* **coverage:** project-only coverage was a DIFFERENT METRIC, not a cleaner one ([#3254](https://github.com/stranske/Workflows/issues/3254)) ([09d2328](https://github.com/stranske/Workflows/commit/09d2328dabdf1d0fd8c0a49c1e851c9ade765336))
* **coverage:** the trend reporter could not fail — an unread baseline scored 0.00% and always "improved" ([#3251](https://github.com/stranske/Workflows/issues/3251)) ([3da34a1](https://github.com/stranske/Workflows/commit/3da34a18d5e3b3eec477604430699c7c9258e26d))
* **health:** measure whether Health 68 COMPARED, not whether it concluded ([#3247](https://github.com/stranske/Workflows/issues/3247)) ([6f7f745](https://github.com/stranske/Workflows/commit/6f7f74561eb676abacbb47639da8c989f745c96e))
* **sync:** give each pair the review date its own rationale records ([#3250](https://github.com/stranske/Workflows/issues/3250)) ([c8459fd](https://github.com/stranske/Workflows/commit/c8459fd1b595f9593755dd62d94bd559317e1020))

## [1.30.5](https://github.com/stranske/Workflows/compare/v1.30.4...v1.30.5) (2026-08-24)


### Bug Fixes

* gate verifier corpus auto-merge review window ([7d64fbf](https://github.com/stranske/Workflows/commit/7d64fbf22fee6f9331eba57179e41d0e3658ba2b))
* gate verifier corpus auto-merge review window ([dc32f14](https://github.com/stranske/Workflows/commit/dc32f14646d4b9b7d1605cd79216fd6e221896e4))
* link optimizer pauses to recovery guide ([d911ce7](https://github.com/stranske/Workflows/commit/d911ce72d30767d8f77dbec22b4396d8217ed220))
* paginate review threads and pin auto-merge head ([761a0f2](https://github.com/stranske/Workflows/commit/761a0f22a0defda4c7740fa685c38f53ee46c466))
* pin review gate action ([f1b4833](https://github.com/stranske/Workflows/commit/f1b4833dd32c1eb5f23a152bf22db6682b1fe568))
* preserve literal GraphQL variables in lint ([40d53d1](https://github.com/stranske/Workflows/commit/40d53d1742ffa0d71424a1ec88f2bfc1aeb3ca5a))
* require Gate before generated sync merges ([36de7a6](https://github.com/stranske/Workflows/commit/36de7a62e0ac74700156adb96c2f8136cd2e63eb))
* require Gate before generated sync merges ([a1641d2](https://github.com/stranske/Workflows/commit/a1641d2bd4ac4b13b641e455a37488dcb9dfc5fb))
* route review gate through API wrapper ([cddd466](https://github.com/stranske/Workflows/commit/cddd466281b508808f5c1bd5224575c0892c2e08))
* **sync:** recheck generated delivery Gate before merge ([399a2c3](https://github.com/stranske/Workflows/commit/399a2c324ed5106cdf9b6cbe8327ff7d82803b3a))
* **sync:** treat importable test modules as local ([#3239](https://github.com/stranske/Workflows/issues/3239)) ([a377fd3](https://github.com/stranske/Workflows/commit/a377fd30ac155cc18978829064ed5b09aa11c34d))

## [1.30.4](https://github.com/stranske/Workflows/compare/v1.30.3...v1.30.4) (2026-08-24)


### Bug Fixes

* **sync:** include retry helper dependencies ([56acb43](https://github.com/stranske/Workflows/commit/56acb439ec0298692a0742dc2e8d18732624ba70))

## [1.30.3](https://github.com/stranske/Workflows/compare/v1.30.2...v1.30.3) (2026-08-24)


### Bug Fixes

* **sync:** close recovered integration alerts ([9f60a00](https://github.com/stranske/Workflows/commit/9f60a0033a8dfc6c8e2b645d7520014080392045))
* **sync:** close recovered integration alerts ([64ff6dc](https://github.com/stranske/Workflows/commit/64ff6dc3ff239ce11bba91545bf2a46c7f906936))

## [1.30.2](https://github.com/stranske/Workflows/compare/v1.30.1...v1.30.2) (2026-08-24)


### Bug Fixes

* **health:** close recovered consumer drift alerts ([#3224](https://github.com/stranske/Workflows/issues/3224)) ([a992e09](https://github.com/stranske/Workflows/commit/a992e09b1bfb602c79512514c51a01c9bb67e642))
* **sync:** modernize dependency campaign terminology ([#3225](https://github.com/stranske/Workflows/issues/3225)) ([9e8a0c9](https://github.com/stranske/Workflows/commit/9e8a0c9904dbf5af64fd074814cc1134ca5cae67))

## [1.30.1](https://github.com/stranske/Workflows/compare/v1.30.0...v1.30.1) (2026-08-24)


### Bug Fixes

* **gate:** the guarded-merge review window is satisfied by the first review, not a quorum ([#3222](https://github.com/stranske/Workflows/issues/3222)) ([7dfe373](https://github.com/stranske/Workflows/commit/7dfe373d29bc3ad2acdfedcb6d3104e6c708946e))
* **health:** classify snapshot as durable ([#3220](https://github.com/stranske/Workflows/issues/3220)) ([4e44925](https://github.com/stranske/Workflows/commit/4e449251ca48d0ae1755d7a14152c52506d3dd0f))
* **health:** pin snapshot with GraphQL ([#3219](https://github.com/stranske/Workflows/issues/3219)) ([22c0960](https://github.com/stranske/Workflows/commit/22c0960afdea405a662225bde5e0b0a171e47ca7))
* **health:** register recurring evidence trackers ([#3221](https://github.com/stranske/Workflows/issues/3221)) ([bae4fd1](https://github.com/stranske/Workflows/commit/bae4fd166e7d3abed15ebb3543dc6bfcb2bb3c18))
* **health:** tolerate exhausted snapshot token ([#3217](https://github.com/stranske/Workflows/issues/3217)) ([bfbf4a0](https://github.com/stranske/Workflows/commit/bfbf4a0c95446c8b798f497e6d9561c6f395f12a))
* **health:** use issue-scoped token for snapshot ([#3215](https://github.com/stranske/Workflows/issues/3215)) ([17721f4](https://github.com/stranske/Workflows/commit/17721f4af1a05a632cfc8ad4bf3d7cde1e7c7577))
* **labels:** paginate existing labels before sync ([#3214](https://github.com/stranske/Workflows/issues/3214)) ([63ca346](https://github.com/stranske/Workflows/commit/63ca3467bbc7e94e41a03feac103fa769e979eb2))
* **sync:** regularize default branch as main ([1452e43](https://github.com/stranske/Workflows/commit/1452e43ddb417e2e509958aa0d07613853096d8a))
* **sync:** regularize default branch as main ([454fc6f](https://github.com/stranske/Workflows/commit/454fc6f78d2b06cc14530c2e219e906b52ea62a5))

## [1.30.0](https://github.com/stranske/Workflows/compare/v1.29.1...v1.30.0) (2026-08-23)


### Features

* **liveness:** auto-review each hold, run daily, and survive the API ([#3196](https://github.com/stranske/Workflows/issues/3196)) ([3c3104a](https://github.com/stranske/Workflows/commit/3c3104a5d54b285ad434bb7c60b668bafa8a5bfe))


### Bug Fixes

* **agents-dedup,health-42:** two bugs the holds were hiding ([#3207](https://github.com/stranske/Workflows/issues/3207)) ([7cdba71](https://github.com/stranske/Workflows/commit/7cdba71df54573c84c5ed3585e028cd0916fbfc1))
* **agents:** pass named secrets on the five workflows still held ([#3206](https://github.com/stranske/Workflows/issues/3206)) ([861847a](https://github.com/stranske/Workflows/commit/861847aa702f9028d55c77ba338a47fd3a30838c))
* **ci:** let non-package consumers use coverage in reusable-10 ([#3202](https://github.com/stranske/Workflows/issues/3202)) ([7f00027](https://github.com/stranske/Workflows/commit/7f000278268226ce2c86c86f0d9520238e5a0e25))
* **health:** restore Health 68 execution and assert durable-tracker liveness ([#3189](https://github.com/stranske/Workflows/issues/3189)) ([72a74ec](https://github.com/stranske/Workflows/commit/72a74ec63c8d90f5cb5267189c6991207ea40a17))
* **labels:** quote label colours so js-yaml keeps them strings ([#3197](https://github.com/stranske/Workflows/issues/3197)) ([28742ea](https://github.com/stranske/Workflows/commit/28742eadf1fb4c888cf0506c73cc046cef42e508))
* **liveness:** install the requests pin the sweep needs ([#3200](https://github.com/stranske/Workflows/issues/3200)) ([7216806](https://github.com/stranske/Workflows/commit/7216806cd5f7623bf7aba27f8c218388d5c2a61c))
* **liveness:** make the sweep importable when run by file path ([#3199](https://github.com/stranske/Workflows/issues/3199)) ([1478857](https://github.com/stranske/Workflows/commit/14788576927db916bf9b3e21bfd6b718837db2cc))
* **runner:** stage error diagnostics outside the checkout, in all four runners ([#3212](https://github.com/stranske/Workflows/issues/3212)) ([866344f](https://github.com/stranske/Workflows/commit/866344fa06f666aec22a5702fd094094858114f3))
* **runner:** write the worker-attempt artifact outside the checkout ([#3210](https://github.com/stranske/Workflows/issues/3210)) ([fa0ba78](https://github.com/stranske/Workflows/commit/fa0ba785988e4a5ee9a25e8dfb8e259626a6aca9))
* **sync:** cover every shared workflow drift pair ([#3194](https://github.com/stranske/Workflows/issues/3194)) ([9f044aa](https://github.com/stranske/Workflows/commit/9f044aa08096e975e4602e40f79bf0bb3d7e64a2))
* **sync:** make sync rationale checks self-validating ([08b1c35](https://github.com/stranske/Workflows/commit/08b1c35312a5cb5f0d3041bf0100614316b133e5))
* **sync:** resolve proof-bound outdated review threads ([#3191](https://github.com/stranske/Workflows/issues/3191)) ([b21dc78](https://github.com/stranske/Workflows/commit/b21dc7887ba6ad8a9851ad982a4bd8865f0a338f))
* **templates:** guard the consumer editable install on packaging metadata ([#3201](https://github.com/stranske/Workflows/issues/3201)) ([2af0965](https://github.com/stranske/Workflows/commit/2af096520a75c3586da4bba76f791360d8066c1e))
* **tokens:** statuses:write aliased to write-repo, so declaring it filtered nothing ([#3213](https://github.com/stranske/Workflows/issues/3213)) ([eb734c7](https://github.com/stranske/Workflows/commit/eb734c75b6622f287bcc8f8383f45a4b6610b02a))
* **tracker-liveness:** retry the probe, and name the hold it finds ([#3208](https://github.com/stranske/Workflows/issues/3208)) ([f592f24](https://github.com/stranske/Workflows/commit/f592f24cc5c64c188ee97b6bf2ccf4166bbda55f))
* **workflows:** stop passing the whole secrets context, fleet-wide ([#3209](https://github.com/stranske/Workflows/issues/3209)) ([650639e](https://github.com/stranske/Workflows/commit/650639e194e3e4a6e8cccd7d578b9447e732391b))

## [1.29.1](https://github.com/stranske/Workflows/compare/v1.29.0...v1.29.1) (2026-08-23)


### Bug Fixes

* **sync:** fail closed on missing manifest sources ([#3193](https://github.com/stranske/Workflows/issues/3193)) ([35267fb](https://github.com/stranske/Workflows/commit/35267fb6c0c487f3ce8631c0c2c1eeaa3013ef10))
* **sync:** report unmeasured create-only positions ([#3190](https://github.com/stranske/Workflows/issues/3190)) ([5ed34a5](https://github.com/stranske/Workflows/commit/5ed34a53982d4bb5f222dcca7dca089289894836))

## [1.29.0](https://github.com/stranske/Workflows/compare/v1.28.2...v1.29.0) (2026-08-23)


### Features

* **health-40:** assert workflow liveness from run history ([#3184](https://github.com/stranske/Workflows/issues/3184)) ([cb2c01f](https://github.com/stranske/Workflows/commit/cb2c01f2ffad538690d10adb2630641f42954a47))


### Bug Fixes

* **agents-dedup:** pass named secrets instead of the whole context ([#3185](https://github.com/stranske/Workflows/issues/3185)) ([ee232ef](https://github.com/stranske/Workflows/commit/ee232ef9a26d10debec6f2189f970628f8610b8e))
* **agents:** make review debt dispatch thread-aware ([2082d07](https://github.com/stranske/Workflows/commit/2082d0774b163b79b46183661883cead0cfa8540))
* **agents:** migrate capability check off check_capability alias ([#3173](https://github.com/stranske/Workflows/issues/3173)) ([5c87b72](https://github.com/stranske/Workflows/commit/5c87b72130df903db5aaa381371dfb61097aba68))
* **agents:** transport bot thread context by artifact ([#3171](https://github.com/stranske/Workflows/issues/3171)) ([2cafe88](https://github.com/stranske/Workflows/commit/2cafe88e5226cbf19e8d3bf36c1b5074e9141fc0))
* **docs-drift:** honor Trend agents filename casing ([fb30d4f](https://github.com/stranske/Workflows/commit/fb30d4f7adf507d5cac0ad352591a6f8cc4f3868))
* **docs-drift:** scope consumer config locally ([#3178](https://github.com/stranske/Workflows/issues/3178)) ([ebf666f](https://github.com/stranske/Workflows/commit/ebf666f28cf9196074640203e1f8d0978189f0ad))
* **issue-optimizer:** read the issue number from env, not interpolation ([#3187](https://github.com/stranske/Workflows/issues/3187)) ([21b9285](https://github.com/stranske/Workflows/commit/21b9285c5dfbdab7097eec3b5b40ed2e95acc615))
* **labels:** restore common feature verb aliases ([#3175](https://github.com/stranske/Workflows/issues/3175)) ([07850bb](https://github.com/stranske/Workflows/commit/07850bbc638d3e294492f824586da2ce3315c8c4))
* **liveness:** judge holds by the newest run, not the held share ([#3188](https://github.com/stranske/Workflows/issues/3188)) ([43528a9](https://github.com/stranske/Workflows/commit/43528a9f1ea30fe720a942c9cfd3c36a30f939b0))
* **sync:** specialize drift repair by consumer ([#3168](https://github.com/stranske/Workflows/issues/3168)) ([607f2ab](https://github.com/stranske/Workflows/commit/607f2ab4cd03dd4bd87d2ec149e4063e30cc9330))
* **sync:** typecheck manifest docs helpers ([#3176](https://github.com/stranske/Workflows/issues/3176)) ([451b609](https://github.com/stranske/Workflows/commit/451b60904e096f60551e911c9758af2df0d39442))
* **sync:** verify signed heads with app token ([#3174](https://github.com/stranske/Workflows/issues/3174)) ([82e70e5](https://github.com/stranske/Workflows/commit/82e70e59b29ce6f85294b8f3720c453b8f83b5bc))

## [1.28.2](https://github.com/stranske/Workflows/compare/v1.28.1...v1.28.2) (2026-08-22)


### Bug Fixes

* **docs:** enforce drift repair evidence ([#3166](https://github.com/stranske/Workflows/issues/3166)) ([2192493](https://github.com/stranske/Workflows/commit/21924937d717f8237c591a5b6e801c017e59dae3))
* **sync:** close docs drift review cluster ([#3167](https://github.com/stranske/Workflows/issues/3167)) ([f49a694](https://github.com/stranske/Workflows/commit/f49a6942b81ab8bcd979f04d45aa44616a5e47cf))
* **sync:** preserve immutable Maint 71 handoff bindings ([269939b](https://github.com/stranske/Workflows/commit/269939b52f40447bbaebd3afad2efee6c8fca88d))

## [1.28.1](https://github.com/stranske/Workflows/compare/v1.28.0...v1.28.1) (2026-08-22)


### Bug Fixes

* **labels:** one inventory for routing labels, and document them ([#3164](https://github.com/stranske/Workflows/issues/3164)) ([abed7c4](https://github.com/stranske/Workflows/commit/abed7c4992da2768a77d3470687e2b4616d0eac4))
* **labels:** restore document documentation alias ([#3162](https://github.com/stranske/Workflows/issues/3162)) ([8774b59](https://github.com/stranske/Workflows/commit/8774b59804077da80671d212e2de714e21799586))

## [1.28.0](https://github.com/stranske/Workflows/compare/v1.27.0...v1.28.0) (2026-08-22)


### Features

* **consumers:** register stranske/Orchestrator, protect its agent rules, fix routing-label drift ([e704e16](https://github.com/stranske/Workflows/commit/e704e161f8d67ede1e62a026c6905f7ff63c1de4))


### Bug Fixes

* **docs:** preserve consumer repair boundaries ([1aedb2f](https://github.com/stranske/Workflows/commit/1aedb2f5cbf2e06cef641638a3f30c9bd2927350))
* **docs:** support consumer drift planning ([13b51ab](https://github.com/stranske/Workflows/commit/13b51ab054fefadeccdf8896a78bb87dad2af7f9))
* **docs:** support consumer drift planning ([f5f96ee](https://github.com/stranske/Workflows/commit/f5f96ee33408e298480ca38a67acd589f57435bf))
* **langchain:** complete label and review contracts ([#3160](https://github.com/stranske/Workflows/issues/3160)) ([e3ca998](https://github.com/stranske/Workflows/commit/e3ca998530ace13c456dc65a0171cd352bf4854a))
* **sync:** grant app token PR read access ([bcf5fd1](https://github.com/stranske/Workflows/commit/bcf5fd1eb2f94c7a76f72e8c4c439c75210e8826))
* **sync:** isolate existing PR lookup from owner PAT quota ([272afa1](https://github.com/stranske/Workflows/commit/272afa1e8c7c1f35338c6385f8aadfc4dc9a564f))

## [1.27.0](https://github.com/stranske/Workflows/compare/v1.26.1...v1.27.0) (2026-08-21)


### Features

* **sync:** deliver managed .gitignore block via maint-68 consumer sync ([#3151](https://github.com/stranske/Workflows/issues/3151)) ([803bc8b](https://github.com/stranske/Workflows/commit/803bc8b5ee95442f732c2b92a192780fcfd0d949))
* **sync:** deliver the managed .gitignore block to consumer repos ([#3148](https://github.com/stranske/Workflows/issues/3148)) ([3e9528c](https://github.com/stranske/Workflows/commit/3e9528cdbaa4379348ec4458032091d20aa13474))


### Bug Fixes

* **docs:** separate root and consumer retry guides ([ddcb6ad](https://github.com/stranske/Workflows/commit/ddcb6ad8dbf2564c837340cc3b1880375752edc7))
* **sync:** keep label docs consumer-specific ([e09fbb4](https://github.com/stranske/Workflows/commit/e09fbb4db47d187e27dbfc5dc14269e1978bc80f))
* **sync:** retire consumer orchestration fallbacks ([59ba349](https://github.com/stranske/Workflows/commit/59ba349c7de2390f9b148d4bd87c891af4ca5549))
* **sync:** retire consumer orchestration fallbacks ([5b95f22](https://github.com/stranske/Workflows/commit/5b95f220ba01e5e6b87b0c8365507b7211378d3a))

## [1.26.1](https://github.com/stranske/Workflows/compare/v1.26.0...v1.26.1) (2026-08-21)


### Bug Fixes

* **deps:** align Ruff 0.16.4 source pins ([#3140](https://github.com/stranske/Workflows/issues/3140)) ([bfcd3c6](https://github.com/stranske/Workflows/commit/bfcd3c6e87c7f64849b3b342e48539f27fb1568b))
* **maint-87:** address generated review findings ([#3146](https://github.com/stranske/Workflows/issues/3146)) ([bdb7f2e](https://github.com/stranske/Workflows/commit/bdb7f2e790947015334a7a8502683969bb4b4254))
* **sync:** honor upstream AGENTS source sections ([#3143](https://github.com/stranske/Workflows/issues/3143)) ([0eacef4](https://github.com/stranske/Workflows/commit/0eacef4602b2139e8b76b8ea43d893d907b3aa3c))
* **sync:** keep retired Trend packages removed ([#3144](https://github.com/stranske/Workflows/issues/3144)) ([d7824f3](https://github.com/stranske/Workflows/commit/d7824f369e19b153cc064d3fb542ef64e9c83911))
* **sync:** make docs drift checks consumer-safe ([#3142](https://github.com/stranske/Workflows/issues/3142)) ([593951e](https://github.com/stranske/Workflows/commit/593951e1365c6483aab4665f2a1fb628e5cd6b7f))

## [1.26.0](https://github.com/stranske/Workflows/compare/v1.25.5...v1.26.0) (2026-08-20)


### Features

* **maint-87:** add the missing caller for docs_drift_fix_agent ([1313499](https://github.com/stranske/Workflows/commit/1313499d51578ff9a8a0644f746d8b9af2f10754))
* **maint-87:** add the missing caller for docs_drift_fix_agent ([5de68c8](https://github.com/stranske/Workflows/commit/5de68c8aeb4aae27df600c09e7de98d5a29dd3cf))


### Bug Fixes

* **maint-87:** address docs drift review findings ([6266d3c](https://github.com/stranske/Workflows/commit/6266d3cf0e5fbc5c5318f94c41c020800d5f52e4))
* **maint-87:** close post-push review gaps ([e5cad91](https://github.com/stranske/Workflows/commit/e5cad91706d4c9336f465234108d00e216dfc831))

## [1.25.5](https://github.com/stranske/Workflows/compare/v1.25.4...v1.25.5) (2026-08-20)


### Bug Fixes

* **sync:** honor consumer merge methods ([090646e](https://github.com/stranske/Workflows/commit/090646e68508000d7fb09d0aeb3616d0b00542e5))
* **sync:** honor consumer merge methods ([20748fb](https://github.com/stranske/Workflows/commit/20748fbe7390696702c749226275c305322a7cfb))
* **sync:** narrow Maint 71 merge-method fallback classifier ([6f7c9a2](https://github.com/stranske/Workflows/commit/6f7c9a28f99cb580fbf3c3f98b15de6195a4e40b))

## [1.25.4](https://github.com/stranske/Workflows/compare/v1.25.3...v1.25.4) (2026-08-16)


### Bug Fixes

* allow Maint 71 delivery reconciliation ([#3131](https://github.com/stranske/Workflows/issues/3131)) ([6e9f703](https://github.com/stranske/Workflows/commit/6e9f7035cb5c2f33530d5af1357b76ca0edb1ca6))
* enforce ready-for-review automation PRs ([83023d3](https://github.com/stranske/Workflows/commit/83023d3df866a9af86ce334e016197a9abb815f9))
* enforce ready-for-review automation PRs ([0f733c8](https://github.com/stranske/Workflows/commit/0f733c8d5e3308153cfa263f730ada61b3e3c39c))
* reconcile explicit admin deliveries ([#3132](https://github.com/stranske/Workflows/issues/3132)) ([f7afdbd](https://github.com/stranske/Workflows/commit/f7afdbdc8db65f7a3d91768bc2e2b77242327418))
* recover legacy draft automation PRs ([b8634c0](https://github.com/stranske/Workflows/commit/b8634c043a37bd8182eb7e949a87dbdaaa0c6ae3))
* **security:** pass belt-dispatcher workflow_dispatch inputs via env instead of script interpolation ([#3127](https://github.com/stranske/Workflows/issues/3127)) ([33a0ad6](https://github.com/stranske/Workflows/commit/33a0ad659afd88ef330f26687c1ec84cbd2b3754))

## [1.25.3](https://github.com/stranske/Workflows/compare/v1.25.2...v1.25.3) (2026-08-16)


### Bug Fixes

* **sync:** bind full promotion to canary source ([#3124](https://github.com/stranske/Workflows/issues/3124)) ([9ec471f](https://github.com/stranske/Workflows/commit/9ec471fca8aa330f396e371b3df3b1608b7b6f6f))
* **sync:** terminate exact-tree no-change deliveries ([#3126](https://github.com/stranske/Workflows/issues/3126)) ([5bbdf0f](https://github.com/stranske/Workflows/commit/5bbdf0fe0d2bea7aa77d485ecab941ce456dc2fa))

## [1.25.2](https://github.com/stranske/Workflows/compare/v1.25.1...v1.25.2) (2026-08-16)


### Bug Fixes

* **sync:** seal fleet delivery before merging ([#3120](https://github.com/stranske/Workflows/issues/3120)) ([c2e1007](https://github.com/stranske/Workflows/commit/c2e1007a7513199e329c4b80e0ccf3e98fccfe69))

## [1.25.1](https://github.com/stranske/Workflows/compare/v1.25.0...v1.25.1) (2026-08-16)


### Bug Fixes

* **sync:** bind canary handoff to exact plan ([#3118](https://github.com/stranske/Workflows/issues/3118)) ([3e4d09e](https://github.com/stranske/Workflows/commit/3e4d09ef15c4a0a358899028f8f5e23b3c43c275))

## [1.25.0](https://github.com/stranske/Workflows/compare/v1.24.2...v1.25.0) (2026-08-16)


### Features

* **langsmith:** add observable pause and freshness protocol ([5489120](https://github.com/stranske/Workflows/commit/5489120d27823326878854f75b761dec2c54fdbf))
* **langsmith:** add observable pause and freshness protocol ([bf7cd4f](https://github.com/stranske/Workflows/commit/bf7cd4faf3f1f57b179f093074cf2f5f7d5987b6))


### Bug Fixes

* **langsmith:** close observability security findings ([5f19772](https://github.com/stranske/Workflows/commit/5f1977283825f08131fd46ff61f90404f82fd654))
* **langsmith:** harden observability sentinel ([b8710da](https://github.com/stranske/Workflows/commit/b8710daa7b06eaa19eda6dc909f3da9781e9c176))
* **langsmith:** publish dashboard without branch writes ([f2d534b](https://github.com/stranske/Workflows/commit/f2d534ba6b2f045f8c0922f638736f90972427ef))
* **langsmith:** publish dashboard without branch writes ([f53f225](https://github.com/stranske/Workflows/commit/f53f2255d5c821254dbfa28d4c694773847de152))
* **langsmith:** route dashboard input through env ([20c7477](https://github.com/stranske/Workflows/commit/20c7477134e1e62556c4800a45272ff4f56f96c1))
* **langsmith:** validate pause health metadata ([4e54ac2](https://github.com/stranske/Workflows/commit/4e54ac242a03efca48eacdbafacdf2d5f0fb7eec))
* **sync:** carry delivery contract with path classifier ([#3117](https://github.com/stranske/Workflows/issues/3117)) ([8b3ef5f](https://github.com/stranske/Workflows/commit/8b3ef5f5c9635307fec47d581a82f2b78ea237bc))

## [1.24.2](https://github.com/stranske/Workflows/compare/v1.24.1...v1.24.2) (2026-08-15)


### Bug Fixes

* **sync:** classify Trend preset data as python ([04c9a37](https://github.com/stranske/Workflows/commit/04c9a37409ec8c873a36294ce1d45755cec06a74))
* **sync:** classify Trend preset data as Python ([b7ed9ff](https://github.com/stranske/Workflows/commit/b7ed9ff4f4b0429cb80e81ee1fdd023784313d4c))

## [1.24.1](https://github.com/stranske/Workflows/compare/v1.24.0...v1.24.1) (2026-08-15)


### Bug Fixes

* **sync:** release candidates past actionable deliveries ([#3111](https://github.com/stranske/Workflows/issues/3111)) ([eede091](https://github.com/stranske/Workflows/commit/eede0912e6e64383a506e82c280393378baa62ff))
* **sync:** restore delivery and keepalive writer auth ([#3109](https://github.com/stranske/Workflows/issues/3109)) ([ed985d6](https://github.com/stranske/Workflows/commit/ed985d6ab178f683eb01c46f09f1d306f7b57e70))

## [1.24.0](https://github.com/stranske/Workflows/compare/v1.23.6...v1.24.0) (2026-08-15)


### Features

* **sync:** publish trusted delivery seal action ([#3108](https://github.com/stranske/Workflows/issues/3108)) ([632eb20](https://github.com/stranske/Workflows/commit/632eb20586f8403219d101e8a982b62efeb94104))


### Bug Fixes

* **keepalive:** use app token in failure reporter ([#3105](https://github.com/stranske/Workflows/issues/3105)) ([c4291b0](https://github.com/stranske/Workflows/commit/c4291b0680c1b68f156c7c9e7cc274fc9104a0c2))
* **sync:** anchor delivery seal outside PR checkout ([#3107](https://github.com/stranske/Workflows/issues/3107)) ([de3246a](https://github.com/stranske/Workflows/commit/de3246a18d2ba3178b7403c54eec2bb843f6fe24))

## [1.23.6](https://github.com/stranske/Workflows/compare/v1.23.5...v1.23.6) (2026-08-15)


### Bug Fixes

* **sync:** preserve bootstrap bytes in consumer template ([#3103](https://github.com/stranske/Workflows/issues/3103)) ([105cb4a](https://github.com/stranske/Workflows/commit/105cb4adfbe4e2e518203b201b51b5d5171f03cf))

## [1.23.5](https://github.com/stranske/Workflows/compare/v1.23.4...v1.23.5) (2026-08-15)


### Bug Fixes

* **keepalive:** preserve trusted running writer ([#3100](https://github.com/stranske/Workflows/issues/3100)) ([52425ef](https://github.com/stranske/Workflows/commit/52425efe79bc98fa6a35fb9ec580105761b0c418))
* model LangSmith fleet evidence states ([#3098](https://github.com/stranske/Workflows/issues/3098)) ([b5b40e5](https://github.com/stranske/Workflows/commit/b5b40e5225e0b5b28bbc76f1490a1e61c58ef97b))
* **sync:** make generated delivery lifecycle self-resuming ([#3096](https://github.com/stranske/Workflows/issues/3096)) ([3ddc9ee](https://github.com/stranske/Workflows/commit/3ddc9ee58d2fac83b11f65dcfa5c5571265c1bc1))

## [1.23.4](https://github.com/stranske/Workflows/compare/v1.23.3...v1.23.4) (2026-08-15)


### Bug Fixes

* **deps:** align mypy 2.3.1 pins ([#3092](https://github.com/stranske/Workflows/issues/3092)) ([655780b](https://github.com/stranske/Workflows/commit/655780bd164211e3a863fa794f3df7926254bf88))
* **sync:** preserve bootstrap contract bytes ([#3091](https://github.com/stranske/Workflows/issues/3091)) ([fe7ca61](https://github.com/stranske/Workflows/commit/fe7ca618eb7e075ad4cb87fd83104f1b1ddfed4d))

## [1.23.3](https://github.com/stranske/Workflows/compare/v1.23.2...v1.23.3) (2026-08-14)


### Bug Fixes

* **sync:** pin bootstrap delivery contract source ([68abfc5](https://github.com/stranske/Workflows/commit/68abfc534e444a5ddb7731336350ed8e038c3824))
* **sync:** pin bootstrap delivery contract source ([139cdce](https://github.com/stranske/Workflows/commit/139cdce9d74f5930ed1def476f7fadd4566dac01))

## [1.23.2](https://github.com/stranske/Workflows/compare/v1.23.1...v1.23.2) (2026-08-14)


### Bug Fixes

* **keepalive:** default recovery to followups hub ([ea1354a](https://github.com/stranske/Workflows/commit/ea1354aa9507835483a89fc35acca01d9d6ca386))
* **keepalive:** default recovery to followups hub ([743bbe1](https://github.com/stranske/Workflows/commit/743bbe1b9b489fe54adc1885f1ae79af9e56792c))
* **sync:** isolate delivery scope and measure convergence ([#3086](https://github.com/stranske/Workflows/issues/3086)) ([4a0bf77](https://github.com/stranske/Workflows/commit/4a0bf7757a876a9c162a4f8f0fa9d31a518f6be8))

## [1.23.1](https://github.com/stranske/Workflows/compare/v1.23.0...v1.23.1) (2026-08-13)


### Bug Fixes

* **deps:** update Ruff to 0.16.3 ([#3081](https://github.com/stranske/Workflows/issues/3081)) ([770c226](https://github.com/stranske/Workflows/commit/770c226a9eeb22be1dc8e1e33511f8aacd5434a8))
* **sync:** make delivery and consumer gates truthful ([#3084](https://github.com/stranske/Workflows/issues/3084)) ([017688f](https://github.com/stranske/Workflows/commit/017688fc075807b55056557749de688a8f9bcc4f))

## [1.23.0](https://github.com/stranske/Workflows/compare/v1.22.3...v1.23.0) (2026-08-13)


### Features

* **runtime:** report consumer sync shadow state ([#3074](https://github.com/stranske/Workflows/issues/3074)) ([5befd18](https://github.com/stranske/Workflows/commit/5befd18432bc6691592876c0981e82476436e597))


### Bug Fixes

* **sync:** unblock trusted delivery bootstrap ([#3079](https://github.com/stranske/Workflows/issues/3079)) ([ed57289](https://github.com/stranske/Workflows/commit/ed57289505e7500ca1db4fa28e1483b56f3555db))

## [1.22.3](https://github.com/stranske/Workflows/compare/v1.22.2...v1.22.3) (2026-08-13)


### Bug Fixes

* **keepalive:** trust only automation state comments ([#3077](https://github.com/stranske/Workflows/issues/3077)) ([590ae80](https://github.com/stranske/Workflows/commit/590ae8053b0ac6ce1f5efd36e9379f240d794e0f))
* **sync:** count timestamped reviewer statuses ([#3078](https://github.com/stranske/Workflows/issues/3078)) ([e15e03c](https://github.com/stranske/Workflows/commit/e15e03c975f9bcc6aec81f29c1d3e72acd6b0e2f))
* **sync:** recover terminal keepalive stops ([#3072](https://github.com/stranske/Workflows/issues/3072)) ([60a0826](https://github.com/stranske/Workflows/commit/60a0826ffbf0d3b600bc92d700c383199944b8fd))

## [1.22.2](https://github.com/stranske/Workflows/compare/v1.22.1...v1.22.2) (2026-08-13)


### Bug Fixes

* **auth:** keep health failure gate runtime-safe ([#3073](https://github.com/stranske/Workflows/issues/3073)) ([d20cec7](https://github.com/stranske/Workflows/commit/d20cec7ce47b6fdfa1a547e7cc4fe35202b8b916))
* **auth:** reject unusable Codex secret updates ([#3071](https://github.com/stranske/Workflows/issues/3071)) ([75d4bf1](https://github.com/stranske/Workflows/commit/75d4bf11c385c82193d15de5863a188b0ace32de))
* **keepalive:** complete authority challenges ([#3066](https://github.com/stranske/Workflows/issues/3066)) ([a4bbb67](https://github.com/stranske/Workflows/commit/a4bbb6709ef939cfc74a3d661a0056c31fa2e64f))
* **sync:** address canary review findings ([#3070](https://github.com/stranske/Workflows/issues/3070)) ([bae175a](https://github.com/stranske/Workflows/commit/bae175aff54d60a96e7a7668636ac044df084e78))

## [1.22.1](https://github.com/stranske/Workflows/compare/v1.22.0...v1.22.1) (2026-08-13)


### Bug Fixes

* sync managed pre-commit tool pins ([#3050](https://github.com/stranske/Workflows/issues/3050)) ([eec4180](https://github.com/stranske/Workflows/commit/eec418055a5f74ca32263f0248c26373133711d7))

## [1.22.0](https://github.com/stranske/Workflows/compare/v1.21.7...v1.22.0) (2026-08-13)


### Features

* record typed completion evidence for shadow sync ([#3056](https://github.com/stranske/Workflows/issues/3056)) ([508dedf](https://github.com/stranske/Workflows/commit/508dedfb5934519302a6320b06e1b0012d802ebc))


### Bug Fixes

* **gate:** fetch classifier base once ([3857adf](https://github.com/stranske/Workflows/commit/3857adfcfa8e92e7ca0787aec892764c555e7855))
* **gate:** fetch classifier base once ([0962d16](https://github.com/stranske/Workflows/commit/0962d163178a27de745590286dfa22eec66796ca))
* **issue-format:** accept tilde provenance fences ([#3064](https://github.com/stranske/Workflows/issues/3064)) ([a246288](https://github.com/stranske/Workflows/commit/a246288a51b66aa46c6f84f580cdf17bd0e54318))
* **sync:** trust base seal contract and visible issue body ([#3061](https://github.com/stranske/Workflows/issues/3061)) ([f2e01a6](https://github.com/stranske/Workflows/commit/f2e01a63813e51bb19a60accdd19c38c58308e86))

## [1.21.7](https://github.com/stranske/Workflows/compare/v1.21.6...v1.21.7) (2026-08-13)


### Bug Fixes

* **sync:** bind review window to head publication ([9ba09a8](https://github.com/stranske/Workflows/commit/9ba09a8e11251cb753566a9fcdac83b5e0ef456e))
* **sync:** keep delivery holds out of autofix ([75d7a6d](https://github.com/stranske/Workflows/commit/75d7a6dc6009a12f1e3dc96532502a0989307ab6))
* **sync:** keep delivery holds out of autofix ([a5450f8](https://github.com/stranske/Workflows/commit/a5450f80e2b9d137d7cefc7a94079df256a18aba))
* **sync:** persist generated autofix hold ([66e9de1](https://github.com/stranske/Workflows/commit/66e9de1827630480fe56d4bb76e7a21ecedeada3))
* **sync:** persist generated autofix hold ([2ca99cc](https://github.com/stranske/Workflows/commit/2ca99cc824ad48232ece2d3d13ac98e137d8afa5))

## [1.21.6](https://github.com/stranske/Workflows/compare/v1.21.5...v1.21.6) (2026-08-12)


### Bug Fixes

* require signed consumer sync commits ([#3052](https://github.com/stranske/Workflows/issues/3052)) ([633d14a](https://github.com/stranske/Workflows/commit/633d14a9ebb2d28d4051c6a64fa86dbee1f694a8))
* **sync:** close delivery review regressions ([#3054](https://github.com/stranske/Workflows/issues/3054)) ([61ade7f](https://github.com/stranske/Workflows/commit/61ade7f7d0a87294dec94e419fbe25ac722f05d6))

## [1.21.5](https://github.com/stranske/Workflows/compare/v1.21.4...v1.21.5) (2026-08-12)


### Bug Fixes

* **sync:** converge delivery in stable reviewed PRs ([#3049](https://github.com/stranske/Workflows/issues/3049)) ([5e4e627](https://github.com/stranske/Workflows/commit/5e4e6279db17f63aeac1185383989669b55f8ce8))

## [1.21.4](https://github.com/stranske/Workflows/compare/v1.21.3...v1.21.4) (2026-08-11)


### Bug Fixes

* **sync:** update behind generated branches before merge ([#3047](https://github.com/stranske/Workflows/issues/3047)) ([d944013](https://github.com/stranske/Workflows/commit/d944013a0b0f13d0bcd9ca77acfce810db12cec9))

## [1.21.3](https://github.com/stranske/Workflows/compare/v1.21.2...v1.21.3) (2026-08-11)


### Bug Fixes

* **issue-format:** close validation gaps ([4ee9e1b](https://github.com/stranske/Workflows/commit/4ee9e1ba34759af7fb41e559e10ee8f74159ca01))

## [1.21.2](https://github.com/stranske/Workflows/compare/v1.21.1...v1.21.2) (2026-08-11)


### Bug Fixes

* **sync:** discover required checks from rulesets ([a361501](https://github.com/stranske/Workflows/commit/a3615019b4c8b4f9b5107a4894881159353853da))
* **sync:** discover required checks from rulesets ([ac0376c](https://github.com/stranske/Workflows/commit/ac0376ca1e0b514045a4aeacca32a046a5af2891))
* **sync:** enforce exact-head review window ([46a5d77](https://github.com/stranske/Workflows/commit/46a5d77ebe44009b13fe6f02abbb50a69c130516))
* **sync:** gate every candidate merge path ([fd61d71](https://github.com/stranske/Workflows/commit/fd61d71bf3f8d187ad4b6c5d5b62fbea10fa7bb1))
* **sync:** make canary evidence durable before merge ([480393f](https://github.com/stranske/Workflows/commit/480393f1b2c92328582af0fd90d7e5349d2392e2))
* **sync:** persist canary evidence before merge ([3585d8a](https://github.com/stranske/Workflows/commit/3585d8a43946d95fe9a85e4d682a2d669d4f09ee))
* **sync:** use canonical required-check fallback ([5b52677](https://github.com/stranske/Workflows/commit/5b526776b7c758ec63ca98b905595defb216f386))

## [1.21.1](https://github.com/stranske/Workflows/compare/v1.21.0...v1.21.1) (2026-08-11)


### Bug Fixes

* **issue-format:** address final sync review findings ([dc0d12d](https://github.com/stranske/Workflows/commit/dc0d12dd3c9cc3c6ee4e0aa6c1b1818ab4bd56c7))
* **issue-format:** recheck eligibility in optimizer ([8fe2a8e](https://github.com/stranske/Workflows/commit/8fe2a8e574a63a01ef63880e6d72c39b21b3aa66))
* **sync:** enforce canary promotion boundary ([f2671b6](https://github.com/stranske/Workflows/commit/f2671b64e945c59b4dba5ed1bc3dfe7d3e5420d8))

## [1.21.0](https://github.com/stranske/Workflows/compare/v1.20.26...v1.21.0) (2026-08-11)


### Features

* **issue-format:** fail issues whose cited paths exist in no repo tree ([#2990](https://github.com/stranske/Workflows/issues/2990)) ([e63314d](https://github.com/stranske/Workflows/commit/e63314db421a4f084b8e6a2ea24ed6ad4bd1e1eb))


### Bug Fixes

* **issue-format:** handle nested fences and format retry ([#3036](https://github.com/stranske/Workflows/issues/3036)) ([0581e62](https://github.com/stranske/Workflows/commit/0581e6266f5ed742d210a9f08762ef8462538d18))
* **tasks:** preserve slash-separated subjective prose ([#3038](https://github.com/stranske/Workflows/issues/3038)) ([73a3ab1](https://github.com/stranske/Workflows/commit/73a3ab13e5196952abc2638c46bd1c155a3d5309))

## [1.20.26](https://github.com/stranske/Workflows/compare/v1.20.25...v1.20.26) (2026-08-10)


### Bug Fixes

* **agents:** address corrected sync review debt ([#3033](https://github.com/stranske/Workflows/issues/3033)) ([8e716a4](https://github.com/stranske/Workflows/commit/8e716a46aa72b98784dcad7a29fb9d2b9c3e9706))

## [1.20.25](https://github.com/stranske/Workflows/compare/v1.20.24...v1.20.25) (2026-08-10)


### Bug Fixes

* **agents:** address sync review debt ([#3024](https://github.com/stranske/Workflows/issues/3024)) ([659e0d8](https://github.com/stranske/Workflows/commit/659e0d80b7054649cb92b85e4895bec556e69ae2))

## [1.20.24](https://github.com/stranske/Workflows/compare/v1.20.23...v1.20.24) (2026-08-10)


### Bug Fixes

* **deps:** promote Renovate verifier CLI repair ([#3030](https://github.com/stranske/Workflows/issues/3030)) ([9e933c3](https://github.com/stranske/Workflows/commit/9e933c3d54ee22d402a0360c07df56e64b22d5f4))

## [1.20.23](https://github.com/stranske/Workflows/compare/v1.20.22...v1.20.23) (2026-08-10)


### Bug Fixes

* **workflows:** complete [#3016](https://github.com/stranske/Workflows/issues/3016) interpolation triage follow-up ([#3023](https://github.com/stranske/Workflows/issues/3023)) ([afc2463](https://github.com/stranske/Workflows/commit/afc2463cdc8eba9d2fc88e4b41da5ac855582641))

## [1.20.22](https://github.com/stranske/Workflows/compare/v1.20.21...v1.20.22) (2026-08-10)


### Bug Fixes

* **agents:** address sync review debt ([#3022](https://github.com/stranske/Workflows/issues/3022)) ([5b8018c](https://github.com/stranske/Workflows/commit/5b8018cda049ee90ad1993b7097d8bbf6c112224))
* **agents:** surface formatter errors in sync consumers ([#3019](https://github.com/stranske/Workflows/issues/3019)) ([e6b4733](https://github.com/stranske/Workflows/commit/e6b4733f0acad6f95d4ffc5fed73cd9ce1e1440b))
* **workflows:** isolate free-text workflow inputs ([#3020](https://github.com/stranske/Workflows/issues/3020)) ([59e3312](https://github.com/stranske/Workflows/commit/59e33123713b7cb65724f642f528c9c4df5730f7)), closes [#3016](https://github.com/stranske/Workflows/issues/3016)

## [1.20.21](https://github.com/stranske/Workflows/compare/v1.20.20...v1.20.21) (2026-08-09)


### Bug Fixes

* **agents:** align formatter and deliberate-break parsing ([#3014](https://github.com/stranske/Workflows/issues/3014)) ([9a1d71e](https://github.com/stranske/Workflows/commit/9a1d71eda49c14739effa19bfe647bb979e96905))

## [1.20.20](https://github.com/stranske/Workflows/compare/v1.20.19...v1.20.20) (2026-08-09)


### Bug Fixes

* **agents:** preserve formatter refinement diagnostics ([#3012](https://github.com/stranske/Workflows/issues/3012)) ([d396cd0](https://github.com/stranske/Workflows/commit/d396cd06d798853100448bc17ceb3a13bce95344))

## [1.20.19](https://github.com/stranske/Workflows/compare/v1.20.18...v1.20.19) (2026-08-09)


### Bug Fixes

* **agents:** address sync review debt ([#3005](https://github.com/stranske/Workflows/issues/3005)) ([4b20bd3](https://github.com/stranske/Workflows/commit/4b20bd38a52f9a78b8b632cbdaf2d16b11ff1a20))
* **agents:** classify conventional local PR branches ([#3008](https://github.com/stranske/Workflows/issues/3008)) ([7a1347e](https://github.com/stranske/Workflows/commit/7a1347e52a420b86ba31940112802701df064f4a))
* **agents:** stop the format guard inverting its own label checks ([#2994](https://github.com/stranske/Workflows/issues/2994)) ([d49a908](https://github.com/stranske/Workflows/commit/d49a90808881026ad7daf2ab841bb138c6a3f419))
* **issues:** harden formatter contract handling ([#3004](https://github.com/stranske/Workflows/issues/3004)) ([102f1fb](https://github.com/stranske/Workflows/commit/102f1fb3f1a95bab7891ab7a1cdc6fc64d411b00))
* **labels:** sync core labels with a cross-repo token and fail the job on write errors ([#3011](https://github.com/stranske/Workflows/issues/3011)) ([d77080c](https://github.com/stranske/Workflows/commit/d77080c2fd3032e4613725b0f94cc955607fe42a))

## [1.20.18](https://github.com/stranske/Workflows/compare/v1.20.17...v1.20.18) (2026-08-09)


### Bug Fixes

* **agents:** release failed format leases safely ([#3001](https://github.com/stranske/Workflows/issues/3001)) ([97df654](https://github.com/stranske/Workflows/commit/97df65434a98b12d473e054e501fc1f1a2d78562))
* **issues:** enforce formatter acceptance validation ([#2999](https://github.com/stranske/Workflows/issues/2999)) ([6e7289a](https://github.com/stranske/Workflows/commit/6e7289a2ef27c688196902139465340d80eaf23c))

## [1.20.17](https://github.com/stranske/Workflows/compare/v1.20.16...v1.20.17) (2026-08-09)


### Bug Fixes

* **agents:** cap issue-format optimizer retries ([#2998](https://github.com/stranske/Workflows/issues/2998)) ([2d664ed](https://github.com/stranske/Workflows/commit/2d664ed7fa3f3984bac0e4a505253e6c9463e896))

## [1.20.16](https://github.com/stranske/Workflows/compare/v1.20.15...v1.20.16) (2026-08-09)


### Bug Fixes

* **agents:** exempt closed issues from the format guard ([#2997](https://github.com/stranske/Workflows/issues/2997)) ([e442592](https://github.com/stranske/Workflows/commit/e4425921e56522d728cfc1eb90895f1606cc9e99))
* **agents:** harden format guard review findings ([#2995](https://github.com/stranske/Workflows/issues/2995)) ([b9c8ac4](https://github.com/stranske/Workflows/commit/b9c8ac4452227df48df84ac7c4e78169c77ec404))
* **agents:** make the optimizer recursion guard actually correlate runs ([#2993](https://github.com/stranske/Workflows/issues/2993)) ([54d8b9e](https://github.com/stranske/Workflows/commit/54d8b9e39cbee72269ff865c94a783fdc989ef8f))

## [1.20.15](https://github.com/stranske/Workflows/compare/v1.20.14...v1.20.15) (2026-08-08)


### Bug Fixes

* **agents:** fail closed format guard revalidation ([fdc561a](https://github.com/stranske/Workflows/commit/fdc561a5423df88576fb3e000c024f30df1611f1))

## [1.20.14](https://github.com/stranske/Workflows/compare/v1.20.13...v1.20.14) (2026-08-08)


### Bug Fixes

* **agents:** preserve format guard recovery ([#2985](https://github.com/stranske/Workflows/issues/2985)) ([d4478ef](https://github.com/stranske/Workflows/commit/d4478ef44b4611055687e770bfe87448c843a1c6))

## [1.20.13](https://github.com/stranske/Workflows/compare/v1.20.12...v1.20.13) (2026-08-08)


### Bug Fixes

* **gate:** dedupe in-flight issue formatting ([#2981](https://github.com/stranske/Workflows/issues/2981)) ([b284230](https://github.com/stranske/Workflows/commit/b28423026654c3d57bc0c34217dee0e836b47e6e))

## [1.20.12](https://github.com/stranske/Workflows/compare/v1.20.11...v1.20.12) (2026-08-08)


### Bug Fixes

* **agents:** skip closed issue bridge events ([#2982](https://github.com/stranske/Workflows/issues/2982)) ([6b1b9ba](https://github.com/stranske/Workflows/commit/6b1b9ba1ea6cc2cfa2c70fbeb8ae9f723a76ae1c))

## [1.20.11](https://github.com/stranske/Workflows/compare/v1.20.10...v1.20.11) (2026-08-08)


### Bug Fixes

* **gate:** harden issue format routing ([#2979](https://github.com/stranske/Workflows/issues/2979)) ([ae3e198](https://github.com/stranske/Workflows/commit/ae3e1989daa43b26a71d1372f312556b2294a63b))

## [1.20.10](https://github.com/stranske/Workflows/compare/v1.20.9...v1.20.10) (2026-08-08)


### Bug Fixes

* **deps:** align canonical ruff 0.16.2 pins ([#2975](https://github.com/stranske/Workflows/issues/2975)) ([fce14d4](https://github.com/stranske/Workflows/commit/fce14d49cbd3dd6e68598edda4eacc01fbfa95c4))

## [1.20.9](https://github.com/stranske/Workflows/compare/v1.20.8...v1.20.9) (2026-08-07)


### Bug Fixes

* **gate:** preserve issue format guard setup failures ([bb2342d](https://github.com/stranske/Workflows/commit/bb2342dbf7d135a1852f5395fc897302913bdb29))
* **gate:** preserve issue format guard setup failures ([712791f](https://github.com/stranske/Workflows/commit/712791f85fa4671dd3b602d7c41078685b6465ad))

## [1.20.8](https://github.com/stranske/Workflows/compare/v1.20.7...v1.20.8) (2026-08-07)


### Bug Fixes

* **gate:** surface issue format validator errors ([#2973](https://github.com/stranske/Workflows/issues/2973)) ([f372eb2](https://github.com/stranske/Workflows/commit/f372eb29469110e7745c58467cb3bf7b0a4f0827))

## [1.20.7](https://github.com/stranske/Workflows/compare/v1.20.6...v1.20.7) (2026-08-07)


### Bug Fixes

* clarify issue format guard label message ([#2971](https://github.com/stranske/Workflows/issues/2971)) ([9180ebd](https://github.com/stranske/Workflows/commit/9180ebd299c34bd9e9cf0dead4eb4081d09a5d04))

## [1.20.6](https://github.com/stranske/Workflows/compare/v1.20.5...v1.20.6) (2026-08-07)


### Bug Fixes

* harden synced issue format guard ([#2969](https://github.com/stranske/Workflows/issues/2969)) ([202f75f](https://github.com/stranske/Workflows/commit/202f75f4b105c4006788d45f862f805af396bd10))

## [1.20.5](https://github.com/stranske/Workflows/compare/v1.20.4...v1.20.5) (2026-08-07)


### Bug Fixes

* **deps:** align canonical coverage 7.15.4 pins ([#2966](https://github.com/stranske/Workflows/issues/2966)) ([963b1f0](https://github.com/stranske/Workflows/commit/963b1f0ea96fdc6369eb1cda6a6ad68085403a29))

## [1.20.4](https://github.com/stranske/Workflows/compare/v1.20.3...v1.20.4) (2026-08-07)


### Bug Fixes

* externalize Maint 71 merge script ([#2965](https://github.com/stranske/Workflows/issues/2965)) ([3c41b10](https://github.com/stranske/Workflows/commit/3c41b10258fc0cc5717641c2b0756bbdce89ab16))

## [1.20.3](https://github.com/stranske/Workflows/compare/v1.20.2...v1.20.3) (2026-08-06)


### Bug Fixes

* harden issue-format guard review follow-ups ([#2963](https://github.com/stranske/Workflows/issues/2963)) ([da4ba1d](https://github.com/stranske/Workflows/commit/da4ba1da24b7904ca249db36f0fd80debe3de697))

## [1.20.2](https://github.com/stranske/Workflows/compare/v1.20.1...v1.20.2) (2026-08-06)


### Bug Fixes

* honor paused issue automation and align format validator ([#2960](https://github.com/stranske/Workflows/issues/2960)) ([ebc3f8c](https://github.com/stranske/Workflows/commit/ebc3f8ca75ed715a7e38e56b5a6ec77c982eb46f))

## [1.20.1](https://github.com/stranske/Workflows/compare/v1.20.0...v1.20.1) (2026-08-06)


### Bug Fixes

* restore agent rail startup recovery ([#2957](https://github.com/stranske/Workflows/issues/2957)) ([7258187](https://github.com/stranske/Workflows/commit/7258187c571182328876f68ab86940b60bc45863))

## [1.20.0](https://github.com/stranske/Workflows/compare/v1.19.19...v1.20.0) (2026-08-06)


### Features

* **fleet:** issue-format guard synced to every consumer repo ([#2956](https://github.com/stranske/Workflows/issues/2956)) ([7084d97](https://github.com/stranske/Workflows/commit/7084d970ec8fdc48b4b41e588532ba745dbe9de4))

## [1.19.19](https://github.com/stranske/Workflows/compare/v1.19.18...v1.19.19) (2026-08-04)


### Bug Fixes

* accept newer PyYAML prereleases safely ([#2953](https://github.com/stranske/Workflows/issues/2953)) ([e46735e](https://github.com/stranske/Workflows/commit/e46735ebef7bd98f91ddab2bfe7168580e790e10))
* harden release and verifier automation ([#2955](https://github.com/stranske/Workflows/issues/2955)) ([ecda8dd](https://github.com/stranske/Workflows/commit/ecda8dd48e776e547216a9fa927e8ebd0e4dbafb))

## [1.19.18](https://github.com/stranske/Workflows/compare/v1.19.17...v1.19.18) (2026-08-04)


### Bug Fixes

* harden probes and verifier content ([#2951](https://github.com/stranske/Workflows/issues/2951)) ([65dd1de](https://github.com/stranske/Workflows/commit/65dd1de0e2da68ad2cb0d788b9fec27108230a39))

## [1.19.17](https://github.com/stranske/Workflows/compare/v1.19.16...v1.19.17) (2026-08-04)


### Bug Fixes

* separate launcher probe typing ([718539e](https://github.com/stranske/Workflows/commit/718539efed7230a4d922aa0ab33d9df4c5402da4))
* separate launcher probe typing ([669d1da](https://github.com/stranske/Workflows/commit/669d1dadfc3f0c82b3074bba47ad94fb19d60b38))

## [1.19.16](https://github.com/stranske/Workflows/compare/v1.19.15...v1.19.16) (2026-08-04)


### Bug Fixes

* distinguish tamper timeouts and pytest launchers ([092cc89](https://github.com/stranske/Workflows/commit/092cc894bf012492c7934c9c6c4a2fb9c2c34463))
* distinguish tamper timeouts and pytest launchers ([290a99d](https://github.com/stranske/Workflows/commit/290a99d96d253c4154ba28da846c5e1edd6c9a99))

## [1.19.15](https://github.com/stranske/Workflows/compare/v1.19.14...v1.19.15) (2026-08-04)


### Bug Fixes

* **gate:** handle tamper OS failures ([54ce915](https://github.com/stranske/Workflows/commit/54ce91553e5629cf8857d17c33a350342368baf7))

## [1.19.14](https://github.com/stranske/Workflows/compare/v1.19.13...v1.19.14) (2026-08-04)


### Bug Fixes

* defer PyYAML repair until needed ([c684142](https://github.com/stranske/Workflows/commit/c684142ab6b8c692a843584ec508fc913b8a19f3))
* defer PyYAML repair until needed ([019b17b](https://github.com/stranske/Workflows/commit/019b17b29fb16b52ee289951ff1e0eed32db7026))
* **gate:** accept PyYAML post releases ([a403abb](https://github.com/stranske/Workflows/commit/a403abb95a94b20b349cfa86c6eaf346969fa0f5))
* mirror deferred runtime repair template ([c7c1072](https://github.com/stranske/Workflows/commit/c7c1072924cacabf21437a5f11a70e5c4e531acc))
* remove checker packaging dependency ([fa35a93](https://github.com/stranske/Workflows/commit/fa35a93d9d28997a016f3745426338284ab113c9))
* remove checker packaging dependency ([0b61c07](https://github.com/stranske/Workflows/commit/0b61c07ecc3b3770269c6d487b095e1850fae2b0))

## [1.19.13](https://github.com/stranske/Workflows/compare/v1.19.12...v1.19.13) (2026-08-04)


### Bug Fixes

* **gate:** align PyYAML runtime checks ([cb0bc5a](https://github.com/stranske/Workflows/commit/cb0bc5a45756c3908a88cf8d86ed3a417ce8024b))
* **gate:** align PyYAML runtime checks ([3b3c951](https://github.com/stranske/Workflows/commit/3b3c951b30b1f401a3ecd14b5670fc76b88d11de))

## [1.19.12](https://github.com/stranske/Workflows/compare/v1.19.11...v1.19.12) (2026-08-04)


### Bug Fixes

* **verifier:** narrow response coercion errors ([82a3684](https://github.com/stranske/Workflows/commit/82a3684d1a29127df10018502dba43fd8ef2b4df))
* **verifier:** narrow response coercion errors ([5d56c56](https://github.com/stranske/Workflows/commit/5d56c56c367c31eeb00ca4b2dfe5836ecaebb357))
* **verifier:** preserve ordinary coercion fallback ([3c22c3e](https://github.com/stranske/Workflows/commit/3c22c3ec022e002253ffdd817b713de010290a31))

## [1.19.11](https://github.com/stranske/Workflows/compare/v1.19.10...v1.19.11) (2026-08-04)


### Bug Fixes

* **gate:** serialize archive command failures ([76033f4](https://github.com/stranske/Workflows/commit/76033f452c9b2316de7b00a4d7ec8d1c96bc3ab2))
* **gate:** serialize archive command failures ([1bfdeba](https://github.com/stranske/Workflows/commit/1bfdebae5d5f123fcf3c4fc22d641c214d1e112d))

## [1.19.10](https://github.com/stranske/Workflows/compare/v1.19.9...v1.19.10) (2026-08-04)


### Bug Fixes

* **gate:** avoid repairing site-disabled Python ([6966daa](https://github.com/stranske/Workflows/commit/6966daad038861e7110655b07ae9f2a01e28a124))
* **gate:** isolate flagged runtime dependency checks ([15fcd38](https://github.com/stranske/Workflows/commit/15fcd38bbb8619f0a5c6faf8a62073b8a7ccc556))
* **gate:** recognize flagged managed pytest ([96d6c19](https://github.com/stranske/Workflows/commit/96d6c194422022185af379beb20559ae532f5d3e))
* **gate:** require yaml probe success sentinel ([0d34a5e](https://github.com/stranske/Workflows/commit/0d34a5ef90e19724bc9bedea0fcf46717bcdd970))

## [1.19.9](https://github.com/stranske/Workflows/compare/v1.19.8...v1.19.9) (2026-08-04)


### Bug Fixes

* **gate:** distinguish YAML test failures ([0bffde5](https://github.com/stranske/Workflows/commit/0bffde53c64727f8343f3fe3573efe0cf0f694ac))
* **gate:** handle uv pytest module mode ([9cde407](https://github.com/stranske/Workflows/commit/9cde40759eb28097061e5e8937a8a4809f6b9f7b))
* **gate:** probe nested uv python pytest ([f565934](https://github.com/stranske/Workflows/commit/f565934c5f2d7c5ed6c9ad9fa918b4f9871e57ba))
* **gate:** resolve general pytest launchers ([1dfb886](https://github.com/stranske/Workflows/commit/1dfb886ad4a1882b96b5186184c5a4bd90ff7daa))
* **gate:** stop at python program selector ([a2c82d4](https://github.com/stranske/Workflows/commit/a2c82d44f8c402a0bc61e1fe1331cc8acd682712))

## [1.19.8](https://github.com/stranske/Workflows/compare/v1.19.7...v1.19.8) (2026-08-04)


### Bug Fixes

* **gate:** harden runtime review fallbacks ([1c42c38](https://github.com/stranske/Workflows/commit/1c42c385a407602720dd4c608108c065e20dd2a0))
* **gate:** harden runtime review fallbacks ([#2928](https://github.com/stranske/Workflows/issues/2928)) ([1c42c38](https://github.com/stranske/Workflows/commit/1c42c385a407602720dd4c608108c065e20dd2a0))

## [1.19.7](https://github.com/stranske/Workflows/compare/v1.19.6...v1.19.7) (2026-08-04)


### Bug Fixes

* **gate:** attribute base setup failures accurately ([a78adc1](https://github.com/stranske/Workflows/commit/a78adc1c89b5378953c5e0192720ac5aa01f9535))
* **gate:** mirror and distinguish command launch errors ([cc6ce7a](https://github.com/stranske/Workflows/commit/cc6ce7a55de76998217fd0959de777313ca7c876))
* **gate:** mirror error-attribution repair to consumers ([c19a139](https://github.com/stranske/Workflows/commit/c19a13909d08dac89329a3f0f1dded3368f6e52e))
* **gate:** satisfy consumer mypy ([b56d9d6](https://github.com/stranske/Workflows/commit/b56d9d6270550f1a73c9a553e8ab5a87c9443366))

## [1.19.6](https://github.com/stranske/Workflows/compare/v1.19.5...v1.19.6) (2026-08-04)


### Bug Fixes

* **gate:** avoid local dependency mutation ([bd20e7c](https://github.com/stranske/Workflows/commit/bd20e7cbe6803b4aeb60207904b1832bcb7ecdf4))
* **gate:** install PyYAML only on demand ([7fe8bc6](https://github.com/stranske/Workflows/commit/7fe8bc692719e94971523b1332abbde43d86965d))
* **gate:** install PyYAML only on demand ([59a4cf8](https://github.com/stranske/Workflows/commit/59a4cf8294ea5ccc58249808c5279d7a058fc445))
* **gate:** narrow PyYAML retry detection ([767bdc7](https://github.com/stranske/Workflows/commit/767bdc702675adaa108c2cb2c0c61ba774e750a7))
* **sync:** harden consumer review fallbacks ([258f761](https://github.com/stranske/Workflows/commit/258f761a0f69f019aabf9d778e1f77cbfef0c258))

## [1.19.5](https://github.com/stranske/Workflows/compare/v1.19.4...v1.19.5) (2026-08-04)


### Bug Fixes

* **gate:** force reinstall broken PyYAML ([5f87a7d](https://github.com/stranske/Workflows/commit/5f87a7dae1cb3b0b6b311e260d19ee6560b05e1f))
* **sync:** address generated review findings ([38cf00e](https://github.com/stranske/Workflows/commit/38cf00ec4f70e1a58259392f0576c664d51960a1))
* **sync:** address generated review findings ([561bbce](https://github.com/stranske/Workflows/commit/561bbced179fadfb7afaa2ccc74998c4e230b946))
* **sync:** address generated review follow-ups ([33e634e](https://github.com/stranske/Workflows/commit/33e634e67ed8ec936ca9eb78e88133b51c6f0857))
* **sync:** address generated review follow-ups ([4d0a2d4](https://github.com/stranske/Workflows/commit/4d0a2d4208cf6657a2e624abb0e65a3a5c739d63))

## [1.19.4](https://github.com/stranske/Workflows/compare/v1.19.3...v1.19.4) (2026-08-04)


### Bug Fixes

* **benchmark:** qualify unknown-category errors ([c8e1cbc](https://github.com/stranske/Workflows/commit/c8e1cbcdbdd0535e390fe4389022edbe4d43fac6))

## [1.19.3](https://github.com/stranske/Workflows/compare/v1.19.2...v1.19.3) (2026-08-04)


### Bug Fixes

* **sync:** clarify generated validation contracts ([802706a](https://github.com/stranske/Workflows/commit/802706a6a61c45f9c13db81038772d0c30a57490))
* **sync:** repair broken PyYAML runtime installs ([c86c08e](https://github.com/stranske/Workflows/commit/c86c08e7c064026cece23be5a205464e49531d76))
* **sync:** repair broken PyYAML runtime installs ([65fdd93](https://github.com/stranske/Workflows/commit/65fdd9390a2bf8be86565751ea58806affdd707b))

## [1.19.2](https://github.com/stranske/Workflows/compare/v1.19.1...v1.19.2) (2026-08-04)


### Bug Fixes

* **sync:** address generated review findings ([561019a](https://github.com/stranske/Workflows/commit/561019a98c90df8f5411de1277c0fb1409081fe0))
* **sync:** preserve CRLF for consumer command launchers ([5874c5e](https://github.com/stranske/Workflows/commit/5874c5e42f10f7735895f2f58a269b7f7481c2cd))
* **sync:** preserve CRLF for consumer command launchers ([a593776](https://github.com/stranske/Workflows/commit/a59377687f3d936d4f335edce632cf2f32e83343))
* **verifier:** preserve split-block whitespace ([76c9383](https://github.com/stranske/Workflows/commit/76c9383ea7c4c4e7f90e7ecc17c70139640004de))

## [1.19.1](https://github.com/stranske/Workflows/compare/v1.19.0...v1.19.1) (2026-08-04)


### Bug Fixes

* **sync:** repair generated review and dependency drift ([#2908](https://github.com/stranske/Workflows/issues/2908)) ([e92136d](https://github.com/stranske/Workflows/commit/e92136d61e5d96a0e774181a317aa6c5c60f0d1c))

## [1.19.0](https://github.com/stranske/Workflows/compare/v1.18.0...v1.19.0) (2026-08-03)


### Features

* add typed capability effect evidence to agent runners ([#2755](https://github.com/stranske/Workflows/issues/2755)) ([b6c2324](https://github.com/stranske/Workflows/commit/b6c232420d6d0e257e2e6ada86c50de041762ca8))
* **codex:** promote Terra runner defaults ([#2904](https://github.com/stranske/Workflows/issues/2904)) ([cbd8673](https://github.com/stranske/Workflows/commit/cbd86733a4ff0142bd66364176ee99b17a7ed122))
* compile consumer sync into one typed normalized plan ([#2756](https://github.com/stranske/Workflows/issues/2756)) ([d1b3994](https://github.com/stranske/Workflows/commit/d1b3994f88c9526175794d4b5ec1f7baf1db9aa0))
* **deps:** preserve agent repairs through promoted dependency PRs ([#2853](https://github.com/stranske/Workflows/issues/2853)) ([090a222](https://github.com/stranske/Workflows/commit/090a22270260d979f425257f78c3178c3157810f))
* **llm:** add evidence-gated model evaluation pipeline ([#2710](https://github.com/stranske/Workflows/issues/2710)) ([7a9e289](https://github.com/stranske/Workflows/commit/7a9e289f18ca1cd6a0059545a82f4a1a8d8d652c))
* **llm:** preflight model pilot candidates ([885ef4e](https://github.com/stranske/Workflows/commit/885ef4e9a28c088d4ba4ef539971513d53acbe4b))
* **maint:** batch canonical dev-tool updates ([#2902](https://github.com/stranske/Workflows/issues/2902)) ([4445fd7](https://github.com/stranske/Workflows/commit/4445fd7d527e396011ac185ae7fb9b3c8ad8b47c))
* **model-eval:** per-provider preflight tolerance so one bad candidate can't abort the pilot ([#2824](https://github.com/stranske/Workflows/issues/2824)) ([9e04b91](https://github.com/stranske/Workflows/commit/9e04b91caa7b895874ce165393107d0c1856b732))
* **model-policy:** exempt un-harvestable categories from the 10-case floor ([#2873](https://github.com/stranske/Workflows/issues/2873)) ([a84a558](https://github.com/stranske/Workflows/commit/a84a5582adb3d08b583486883bf6eaa58dcbff61))
* **model-promotion:** teach model_family a github-models publisher rule ([#2855](https://github.com/stranske/Workflows/issues/2855)) ([4464b6b](https://github.com/stranske/Workflows/commit/4464b6ba6f05017fb22f3bc8460aa3ad95f07de1))
* **pdf-extract:** scaffold shared extraction package ([46b1b3d](https://github.com/stranske/Workflows/commit/46b1b3decfe2c14541d321ec9c8b02a36d840364))
* publish bounded consumer-sync shadow evidence ([#2757](https://github.com/stranske/Workflows/issues/2757)) ([5aa070b](https://github.com/stranske/Workflows/commit/5aa070b65cbdab6a1ab80554e35d7dac9206239e))
* **renovate:** bound fleet maintenance intake ([#2893](https://github.com/stranske/Workflows/issues/2893)) ([18f25a9](https://github.com/stranske/Workflows/commit/18f25a9c95f1a1e09a3dc349a6b127d2e4423b9a))
* **renovate:** stop consumer Renovate from editing Maint 68-owned files ([#2892](https://github.com/stranske/Workflows/issues/2892)) ([22f2393](https://github.com/stranske/Workflows/commit/22f2393276beb6bc66823d9401adb0743cdb43b5))
* **sync:** gate fleet fan-out on consumer canaries ([#2886](https://github.com/stranske/Workflows/issues/2886)) ([40dd4e8](https://github.com/stranske/Workflows/commit/40dd4e81f9cd26a6cd4c780111c3e981372d5677))
* **sync:** lease generated delivery attempts ([#2895](https://github.com/stranske/Workflows/issues/2895)) ([d1e5020](https://github.com/stranske/Workflows/commit/d1e50200d58bf0a1786cb5ace2af0af5b06ea5b4))
* **sync:** publish maintenance efficiency SLOs ([#2896](https://github.com/stranske/Workflows/issues/2896)) ([9c49bc6](https://github.com/stranske/Workflows/commit/9c49bc63ea0319243d26df537b1c69d59f0f2839))
* **sync:** reconcile generated delivery handoffs ([#2898](https://github.com/stranske/Workflows/issues/2898)) ([f425c5c](https://github.com/stranske/Workflows/commit/f425c5ca7ebd33f0777abef32ffe619b1a4d8197))


### Bug Fixes

* address shared sync review blockers ([#2778](https://github.com/stranske/Workflows/issues/2778)) ([6e6c929](https://github.com/stranske/Workflows/commit/6e6c92979287018064fbd77d6a6a348303de653b))
* align consumer model registry contract ([#2775](https://github.com/stranske/Workflows/issues/2775)) ([a7afe69](https://github.com/stranske/Workflows/commit/a7afe69fe9ee7453db209f9eca55662ccf290b42))
* align dev version sync PR body ([#2733](https://github.com/stranske/Workflows/issues/2733)) ([001bfed](https://github.com/stranske/Workflows/commit/001bfed196df05888936b88c45082d6592f6b25c))
* apply tracker:durable label when creating/updating weekly metrics tracker issue ([8ae71a9](https://github.com/stranske/Workflows/commit/8ae71a9f15f984aa64a6656a2fc7916c245671c6))
* baseline issue optimizer template drift ([#2732](https://github.com/stranske/Workflows/issues/2732)) ([8b528fc](https://github.com/stranske/Workflows/commit/8b528fc9e8ad59974f51b41697d3183e7bd5f18b))
* **branch-protection:** assert the reviewed policy instead of an aspirational one ([#2888](https://github.com/stranske/Workflows/issues/2888)) ([2321dbe](https://github.com/stranske/Workflows/commit/2321dbeb8da1ac6f07865ad387bb07eef053fbf4))
* **branch-protection:** stop requiring a conditionally-posted status context ([#2872](https://github.com/stranske/Workflows/issues/2872)) ([3bf9a1a](https://github.com/stranske/Workflows/commit/3bf9a1ac3b3c1d7c2dd76b2805c4995daea406a2))
* clarify slot validation and config diagnostics ([#2804](https://github.com/stranske/Workflows/issues/2804)) ([01d9d86](https://github.com/stranske/Workflows/commit/01d9d86fc5f5870e0751dfe43244a3795da3f948))
* close model registry review gaps ([#2780](https://github.com/stranske/Workflows/issues/2780)) ([b1c7bcc](https://github.com/stranske/Workflows/commit/b1c7bccc1b3c0b32f1dc577f035b001bfb6ced72))
* close the review findings that landed after their PRs merged ([#2890](https://github.com/stranske/Workflows/issues/2890)) ([6b845c2](https://github.com/stranske/Workflows/commit/6b845c266a19508229c5bb6a6edf1f6f1aae966a))
* **consumers:** vendor config into consumer LLM workflows ([a87536c](https://github.com/stranske/Workflows/commit/a87536c29263130541efeebe253362b5f89ef762))
* **deps:** route promotion PR source context ([#2857](https://github.com/stranske/Workflows/issues/2857)) ([8497346](https://github.com/stranske/Workflows/commit/8497346197ad56ace77f48e2c429c63a79fbb9ea))
* **deps:** update non-major updates ([#2845](https://github.com/stranske/Workflows/issues/2845)) ([097dd9d](https://github.com/stranske/Workflows/commit/097dd9d61248ebec82df12bcc85ac49458de2ff4))
* fail closed on empty LLM config overrides ([#2800](https://github.com/stranske/Workflows/issues/2800)) ([405eeaa](https://github.com/stranske/Workflows/commit/405eeaa1273ed8545c79f7046bdbd797c20c4d89))
* harden auto-pilot stall handoffs ([#2826](https://github.com/stranske/Workflows/issues/2826)) ([31339e1](https://github.com/stranske/Workflows/commit/31339e1d9ba1cedd23648639e271c3c1cabbe939))
* harden consumer model slot resolution ([#2785](https://github.com/stranske/Workflows/issues/2785)) ([37477cb](https://github.com/stranske/Workflows/commit/37477cb6c9d8e29f9640b4fd84cdbc1e3e745b03))
* harden dependency repair promotion trust ([#2867](https://github.com/stranske/Workflows/issues/2867)) ([085c707](https://github.com/stranske/Workflows/commit/085c7070d9d767976b8b17c78bb2c4d9395cf680))
* harden synced model registry slots ([#2794](https://github.com/stranske/Workflows/issues/2794)) ([57a384d](https://github.com/stranske/Workflows/commit/57a384d958a5fbff23aa3b2c9ec9780ac8c95bb3))
* harden synced registry and keepalive helpers ([#2793](https://github.com/stranske/Workflows/issues/2793)) ([f2d175d](https://github.com/stranske/Workflows/commit/f2d175db81336e9c314c9d1ec82260512ff5cf09))
* harden synced registry contracts ([#2806](https://github.com/stranske/Workflows/issues/2806)) ([d492af9](https://github.com/stranske/Workflows/commit/d492af983de2f0adbaded974b904e632b5ff79ef))
* ignore tier slots with malformed registry ([#2724](https://github.com/stranske/Workflows/issues/2724)) ([057152b](https://github.com/stranske/Workflows/commit/057152b9e613771a64d1c0cb1bd019fd5181ac99))
* include agent registry in maint 68 checkout ([#2774](https://github.com/stranske/Workflows/issues/2774)) ([c8a93d2](https://github.com/stranske/Workflows/commit/c8a93d2d2e035463f2621dd120a1ed43cb2e791d))
* include manifest sources in sync sparse checkout ([#2773](https://github.com/stranske/Workflows/issues/2773)) ([34f273a](https://github.com/stranske/Workflows/commit/34f273ad7283b59dc050b01867e14e041d2da71d))
* keep template model registry fresh ([#2719](https://github.com/stranske/Workflows/issues/2719)) ([fd8335c](https://github.com/stranske/Workflows/commit/fd8335c86427a6266972f29d302d4b95ee20f3a6))
* **llm-config:** propagate the advanced selections to the consumer template ([#2874](https://github.com/stranske/Workflows/issues/2874)) ([3d57222](https://github.com/stranske/Workflows/commit/3d5722246390dd6d7c9017c98a808394713ebc39))
* **llm:** install provider clients for model pilot ([5e14605](https://github.com/stranske/Workflows/commit/5e14605d8ffb6f437672c914cb98ad8ab1870c4c))
* **llm:** namespace github-models model ids for the GA endpoint (bare id → 404) ([#2825](https://github.com/stranske/Workflows/issues/2825)) ([fcf8c21](https://github.com/stranske/Workflows/commit/fcf8c214572a6465b121be6315c4fc9217f2367f))
* **llm:** omit temperature for Anthropic models that reject it (unblocks verifier eval of Opus 4.8 / Claude 5) ([#2822](https://github.com/stranske/Workflows/issues/2822)) ([5275c48](https://github.com/stranske/Workflows/commit/5275c48a580cc0dde93c3b001b6d78b34ca46ad1))
* **llm:** run model evaluation pilot as a module ([449f42d](https://github.com/stranske/Workflows/commit/449f42d8da33b3ff35e1b0920ec81c870caf1d22))
* **maint:** close [#2882](https://github.com/stranske/Workflows/issues/2882) verifier CONCERNS gaps ([#2903](https://github.com/stranske/Workflows/issues/2903)) ([1e303fc](https://github.com/stranske/Workflows/commit/1e303fcedb6bd114cb2f5a791a1d2fa05d16d949))
* **meta:** suppress issue links for dependency promotions ([#2862](https://github.com/stranske/Workflows/issues/2862)) ([f2d406b](https://github.com/stranske/Workflows/commit/f2d406bfd9b3edc1047ed0ecc7e81f06d8774969))
* pin consumer LLM workflow installs ([#2730](https://github.com/stranske/Workflows/issues/2730)) ([87a5587](https://github.com/stranske/Workflows/commit/87a55876636848594aabcc541dc49b1ff5e3d80f))
* port auto-label campaign guards to consumers ([#2851](https://github.com/stranske/Workflows/issues/2851)) ([9959061](https://github.com/stranske/Workflows/commit/995906154fce5687808406253bf9e321d5e7682f))
* preserve consumer Ruff selections with 0.16 ([#2840](https://github.com/stranske/Workflows/issues/2840)) ([fdd8007](https://github.com/stranske/Workflows/commit/fdd8007bf3428de22c4848383a692870c8ab6c6c))
* preserve consumer slot compatibility ([#2781](https://github.com/stranske/Workflows/issues/2781)) ([7452d5a](https://github.com/stranske/Workflows/commit/7452d5ab4f1c6950a1299736363912a306956997))
* preserve CRLF for Windows command files ([#2859](https://github.com/stranske/Workflows/issues/2859)) ([1ad4624](https://github.com/stranske/Workflows/commit/1ad4624d819226bf0315cd26061d91f0f1f851da))
* preserve model registry checker package import ([#2809](https://github.com/stranske/Workflows/issues/2809)) ([50e71db](https://github.com/stranske/Workflows/commit/50e71db08e03e46028cc5938384cd5eefa9f34d0))
* preserve reviewed model fallback ([#2779](https://github.com/stranske/Workflows/issues/2779)) ([a141a24](https://github.com/stranske/Workflows/commit/a141a2437526e4bda4655bd25f0990f3701d23a0))
* preserve slot allowlist fail-closed behavior ([#2797](https://github.com/stranske/Workflows/issues/2797)) ([aff17b0](https://github.com/stranske/Workflows/commit/aff17b0f8036e2eb5ab7ec8fee89f0f2509f4ebf))
* refresh existing dev-tool sync branches ([#2830](https://github.com/stranske/Workflows/issues/2830)) ([5d25a44](https://github.com/stranske/Workflows/commit/5d25a4415c2eddded7d9c273be276d34e32fbf37))
* repair shared sync gate failures ([#2722](https://github.com/stranske/Workflows/issues/2722)) ([ff79b33](https://github.com/stranske/Workflows/commit/ff79b33c02414d7dafcfb7b519d07dbdc1d6dabe))
* request Actions capability for auto-pilot create-pr dispatches ([#2870](https://github.com/stranske/Workflows/issues/2870)) ([b232bb1](https://github.com/stranske/Workflows/commit/b232bb145fd6a6d7d10f26eb5025002990e68252))
* request Actions capability for auto-pilot handoff ([#2869](https://github.com/stranske/Workflows/issues/2869)) ([81e5821](https://github.com/stranske/Workflows/commit/81e582110374494ca65284b8895cc13ae67ba1a7))
* restore backplane reference artifact ([6391edf](https://github.com/stranske/Workflows/commit/6391edfd55542d72b5edd539e13d7161e661fef0))
* restore legacy registry sync compatibility ([90948f1](https://github.com/stranske/Workflows/commit/90948f1f7658adea6947f324abeab0ae7063a9d9))
* restore LLM slot bootstrap compatibility ([#2796](https://github.com/stranske/Workflows/issues/2796)) ([53f18ad](https://github.com/stranske/Workflows/commit/53f18adb9b2a7f4afd36de13778af954de160dfd))
* retain ignored llm registry tier parameter ([#2837](https://github.com/stranske/Workflows/issues/2837)) ([885905e](https://github.com/stranske/Workflows/commit/885905e8ed8d4aa7510d41bd31a079f69628fea3))
* retain upgraded LLM provider pins ([#2838](https://github.com/stranske/Workflows/issues/2838)) ([cb78bf2](https://github.com/stranske/Workflows/commit/cb78bf2ff08a8e70fc5ac156801acfc0b7465b08))
* **scripts:** drop dead run_tests.sh recommendation from check_test_dependencies.sh ([#2835](https://github.com/stranske/Workflows/issues/2835)) ([d362a6c](https://github.com/stranske/Workflows/commit/d362a6c6adcd1306de28d9b126a2d04d6faead0c))
* sync all dev dependency pin surfaces ([#2790](https://github.com/stranske/Workflows/issues/2790)) ([4dd7de2](https://github.com/stranske/Workflows/commit/4dd7de2c55ebae1fed4f3427043f7f2edac7ac88))
* **sync:** classify covered consumer drift ([#2885](https://github.com/stranske/Workflows/issues/2885)) ([79db012](https://github.com/stranske/Workflows/commit/79db012664ec949204fb7d5080f1dab6d158b7b3))
* **sync:** close [#2881](https://github.com/stranske/Workflows/issues/2881) verifier CONCERNS gaps ([#2900](https://github.com/stranske/Workflows/issues/2900)) ([df80ffd](https://github.com/stranske/Workflows/commit/df80ffdc51c357108308abd30c26d34dea894ce1))
* **sync:** persist Maint 71 delivery handoffs ([#2899](https://github.com/stranske/Workflows/issues/2899)) ([5b7a926](https://github.com/stranske/Workflows/commit/5b7a9268f9a3d3fd62af1866867723f9b103ff71))
* **sync:** safely refresh matching leased deliveries ([#2901](https://github.com/stranske/Workflows/issues/2901)) ([376c3d7](https://github.com/stranske/Workflows/commit/376c3d7f338dc88b2360ccc5f07a39b8c66fc4bf))
* tolerate missing durable tracker labels ([#2772](https://github.com/stranske/Workflows/issues/2772)) ([ffca68a](https://github.com/stranske/Workflows/commit/ffca68a7e5fe66e6d3674410ecf2d302897821f1))
* unblock generated maintenance waves ([#2789](https://github.com/stranske/Workflows/issues/2789)) ([47304ed](https://github.com/stranske/Workflows/commit/47304edda491ca61939d8ef5977749b9d4ad9f82))
* use non-cone checkout for runner base action ([#2745](https://github.com/stranske/Workflows/issues/2745)) ([f3036c1](https://github.com/stranske/Workflows/commit/f3036c1c81ef6db62ddde70dc5f393cf860ea7e1))
* **verifier:** normalize structured provider content ([#2887](https://github.com/stranske/Workflows/issues/2887)) ([2e3e5b3](https://github.com/stranske/Workflows/commit/2e3e5b34957b835f7af951bc5c682f7292d6abcc))
* **verifier:** vendor the LLM model registry into .workflows-lib ([#2850](https://github.com/stranske/Workflows/issues/2850)) ([fa2253e](https://github.com/stranske/Workflows/commit/fa2253e9c3e0d1969a26e690c2d9b2ed92988857))

## [1.18.0](https://github.com/stranske/Workflows/compare/v1.17.5...v1.18.0) (2026-06-30)


### Features

* **llm:** add model registry freshness gate ([accfd30](https://github.com/stranske/Workflows/commit/accfd30339314c08631840947a6288ecfd9c5b6f))
* refactor duplicate detection retry helpers ([#2587](https://github.com/stranske/Workflows/issues/2587)) ([2769999](https://github.com/stranske/Workflows/commit/27699998deedd775e47128af5431ecd2fd818609))
* split run contract missing-envelope decision helpers ([#2572](https://github.com/stranske/Workflows/issues/2572)) ([4c2b86b](https://github.com/stranske/Workflows/commit/4c2b86b898b503d514eeda6945d790bbb82306ab))


### Bug Fixes

* honor provider slot fallbacks ([#2718](https://github.com/stranske/Workflows/issues/2718)) ([5afdb2a](https://github.com/stranske/Workflows/commit/5afdb2a6a222d9834f0a62886ea60ab272405796))

## [1.17.5](https://github.com/stranske/Workflows/compare/v1.17.4...v1.17.5) (2026-06-26)


### Bug Fixes

* align agents guard fallback pin ([#2540](https://github.com/stranske/Workflows/issues/2540)) ([2026107](https://github.com/stranske/Workflows/commit/202610726b6aefa1673a9dde7dfe14bc5a8ee5e5))

## [1.17.4](https://github.com/stranske/Workflows/compare/v1.17.3...v1.17.4) (2026-06-25)


### Bug Fixes

* constrain Fine-Art jsonschema renovate updates ([#2533](https://github.com/stranske/Workflows/issues/2533)) ([4109fe7](https://github.com/stranske/Workflows/commit/4109fe716e139d848e2026490c5324c03a624210))

## [1.17.3](https://github.com/stranske/Workflows/compare/v1.17.2...v1.17.3) (2026-06-23)


### Bug Fixes

* harden synced design system helper ([#2516](https://github.com/stranske/Workflows/issues/2516)) ([96021ef](https://github.com/stranske/Workflows/commit/96021efe31cc7378fd7e3c8d92d4dd8c5b58b440))

## [1.17.2](https://github.com/stranske/Workflows/compare/v1.17.1...v1.17.2) (2026-06-23)


### Bug Fixes

* clear design system sync review debt ([#2514](https://github.com/stranske/Workflows/issues/2514)) ([d188a4e](https://github.com/stranske/Workflows/commit/d188a4e92b82270579e03ac2f8b860a9fa5678af))

## [1.17.1](https://github.com/stranske/Workflows/compare/v1.17.0...v1.17.1) (2026-06-23)


### Bug Fixes

* harden synced design system helpers ([#2511](https://github.com/stranske/Workflows/issues/2511)) ([dfe0854](https://github.com/stranske/Workflows/commit/dfe0854ae9b1ba1c616e4b57fb498f283ea3216f))

## [1.17.0](https://github.com/stranske/Workflows/compare/v1.16.0...v1.17.0) (2026-06-23)


### Features

* **design-system:** graduate shared design system into the consumer sync ([#2508](https://github.com/stranske/Workflows/issues/2508)) ([64a8012](https://github.com/stranske/Workflows/commit/64a8012fcf61ffb010aed2c2f3e0e97f8766826c))

## [1.16.0](https://github.com/stranske/Workflows/compare/v1.15.2...v1.16.0) (2026-06-22)


### Features

* **langsmith:** add Travel-Plan-Permission, LMS, Fine-Art-Archive to fleet registry ([#2487](https://github.com/stranske/Workflows/issues/2487)) ([06add34](https://github.com/stranske/Workflows/commit/06add3454a981f03c2557641b2b634cb442e632e))
* **repo-review:** surface dynamic run-evidence in the weekly evaluator ([#2474](https://github.com/stranske/Workflows/issues/2474)) ([491bc31](https://github.com/stranske/Workflows/commit/491bc31b0f686bb963d9278e808fb079402c6dae))


### Bug Fixes

* align llm provider fallback models ([#2501](https://github.com/stranske/Workflows/issues/2501)) ([f4fa438](https://github.com/stranske/Workflows/commit/f4fa43827665268e99f8c9759a1e3f80aead3131))
* clear sync review debt at source ([#2498](https://github.com/stranske/Workflows/issues/2498)) ([8211687](https://github.com/stranske/Workflows/commit/821168725d0568cade5bb9a18fc58cab97657975))
* consume blocked llm override before provider fallback ([#2499](https://github.com/stranske/Workflows/issues/2499)) ([6f2b9df](https://github.com/stranske/Workflows/commit/6f2b9df2c694c746ec71a1cd20fdcf6460754b6f))
* harden orchestrator skill materialization ([#2495](https://github.com/stranske/Workflows/issues/2495)) ([1bc0f23](https://github.com/stranske/Workflows/commit/1bc0f231da20f5596199ce25d3923f9230ac4b76))
* honor llm registry provider blocks ([#2502](https://github.com/stranske/Workflows/issues/2502)) ([9eda7b4](https://github.com/stranske/Workflows/commit/9eda7b48d198b4559dcde7d25deec18a6a917468))
* **maint-71:** gate sync-PR merges on required checks, not a name denylist ([#2486](https://github.com/stranske/Workflows/issues/2486)) ([2a5ec86](https://github.com/stranske/Workflows/commit/2a5ec866287709970a160c950f3392e260c31abf))
* resolve consumer autofix workflow ref fallback ([c7e690e](https://github.com/stranske/Workflows/commit/c7e690e2d0e95c7e424a5500f744c8c0b13f85f9))
* restore shared llm client resolution ([#2500](https://github.com/stranske/Workflows/issues/2500)) ([680260c](https://github.com/stranske/Workflows/commit/680260c913e1c136e0b0ba11c07a760e23c26b0c))
* **runners:** preserve agent run-base checkout ([9ed1ab5](https://github.com/stranske/Workflows/commit/9ed1ab5b484f619b90fa48d4c14c614b99ac7086))
* sync llm registry helper to consumers ([#2496](https://github.com/stranske/Workflows/issues/2496)) ([0b04de7](https://github.com/stranske/Workflows/commit/0b04de717dcadc23aea9e2eca0b8679d27e90666))

## [1.15.2](https://github.com/stranske/Workflows/compare/v1.15.1...v1.15.2) (2026-06-19)


### Bug Fixes

* guard runtime-ac external merge lanes ([0fb465a](https://github.com/stranske/Workflows/commit/0fb465a74b724e4655003bae1cff9c57d10fffb1))

## [1.15.1](https://github.com/stranske/Workflows/compare/v1.15.0...v1.15.1) (2026-06-19)


### Bug Fixes

* allow guarded dependency workflow updates ([5537bf0](https://github.com/stranske/Workflows/commit/5537bf0303890ca727cb15a11ab0aa14358271d4))
* preserve release-please PR bodies ([#2467](https://github.com/stranske/Workflows/issues/2467)) ([9cee0b3](https://github.com/stranske/Workflows/commit/9cee0b32c80f5d9d87651934618302c71ea8ceaa))

## [1.15.0](https://github.com/stranske/Workflows/compare/v1.14.0...v1.15.0) (2026-06-18)


### Features

* **#2336:** add agent-stub garbage collector (prune_agent_stubs.py + maint-84) ([#2339](https://github.com/stranske/Workflows/issues/2339)) ([e43b361](https://github.com/stranske/Workflows/commit/e43b36147923303e27daca30d13ff2f8a0dbf8a4))
* add agent-event-eligibility composite action ([8c7c215](https://github.com/stranske/Workflows/commit/8c7c215cc2a88605684e357d7a53443dc07dcb3a))
* add artifact-cache composite action ([154d5a2](https://github.com/stranske/Workflows/commit/154d5a2e45a4d5428f4545d448a0d7a23a25e1fe))
* add deterministic docs-drift detector (scripts/check_docs_drift.py) ([#2416](https://github.com/stranske/Workflows/issues/2416)) ([c38cdd6](https://github.com/stranske/Workflows/commit/c38cdd6a0b27c60c9adf3d6ea3d2640084048d59))
* add issue-pr-context-assembly helper with token budget caps ([b0a0bc9](https://github.com/stranske/Workflows/commit/b0a0bc9eb5665d3013640157ccdd435eaf73e7bb))
* add path-classifier action ([#2000](https://github.com/stranske/Workflows/issues/2000)) ([c914b9a](https://github.com/stranske/Workflows/commit/c914b9ae05583862a9dcfad5982b4a754889852d))
* add release-please for automated releases ([#2408](https://github.com/stranske/Workflows/issues/2408)) ([4e380d1](https://github.com/stranske/Workflows/commit/4e380d18ed1825156ed6a308a5de3547f3ea47f2))
* add reusable-ci-scope helper for changed-input scenario selection ([6f8c388](https://github.com/stranske/Workflows/commit/6f8c388ef96a8275e101ac71d220dedcb10fe740))
* add Semgrep CE security scan (health-52-semgrep.yml) ([#2375](https://github.com/stranske/Workflows/issues/2375)) ([165f019](https://github.com/stranske/Workflows/commit/165f019bcc2bb4855dac00a7b39681ea3517f6c3))
* add shared runner library for prompt assembly + dispatch debounce ([#2024](https://github.com/stranske/Workflows/issues/2024)) ([cd18b3e](https://github.com/stranske/Workflows/commit/cd18b3e761d6483ec96a1d05a17b4712e5bb0ae3))
* add shared verifier config module ([#2038](https://github.com/stranske/Workflows/issues/2038)) ([7952540](https://github.com/stranske/Workflows/commit/7952540763fe342531e91b73eec1aea25eb28cde))
* add state-fingerprint shared helper for unchanged-state skip ([#1998](https://github.com/stranske/Workflows/issues/1998)) ([ac4b539](https://github.com/stranske/Workflows/commit/ac4b539c324c54ee8b53b0b57be389ee700413da))
* add sync-tracker-state shared library ([7e0c7ee](https://github.com/stranske/Workflows/commit/7e0c7eea16fe30b52124d75c86402616f747e242))
* add sync-tracker-state shared library ([89af857](https://github.com/stranske/Workflows/commit/89af8579f88c3ff7522780eb0ac85caf15d6f8d8))
* **agents:** add Cursor as a keepalive coding agent ([#2317](https://github.com/stranske/Workflows/issues/2317)) ([c505126](https://github.com/stranske/Workflows/commit/c50512601f8511951f2f8cb6549f8f33c94ec3b1))
* **agents:** add Gemini as a keepalive coding agent ([37aa314](https://github.com/stranske/Workflows/commit/37aa31432df0343c898056177c1d0be719ea4046))
* **agents:** wire agent:cursor into the autofix loop (Phase 1b) ([#2321](https://github.com/stranske/Workflows/issues/2321)) ([dbd9985](https://github.com/stranske/Workflows/commit/dbd998579752c0e06f4a429c418969c25430543e))
* **baseline-kit:** JSON/API response snapshot helper (api-snapshot modality) ([#2207](https://github.com/stranske/Workflows/issues/2207)) ([ea8ab51](https://github.com/stranske/Workflows/commit/ea8ab51fe05adb11087c29d0c669814ee50c39c9))
* **ci:** add maint-48 monthly docs-drift audit (seeds a scoped lane-actionable issue) ([#2367](https://github.com/stranske/Workflows/issues/2367)) ([d802198](https://github.com/stranske/Workflows/commit/d802198778bbfecf87904dbf1b4f079cf535959c))
* **ci:** add OpenSSF Scorecard report-only workflow ([#2376](https://github.com/stranske/Workflows/issues/2376)) ([#2377](https://github.com/stranske/Workflows/issues/2377)) ([d901069](https://github.com/stranske/Workflows/commit/d901069f322190b50a2b13540f539baadb267dc2))
* **ci:** add reusable cross-repo smoke workflow ([#2378](https://github.com/stranske/Workflows/issues/2378)) ([036af6c](https://github.com/stranske/Workflows/commit/036af6c05ac4d2f70e87bbd55c3cbaf2e8720220))
* extract auto-pilot transition logic ([#2051](https://github.com/stranske/Workflows/issues/2051)) ([a7bea98](https://github.com/stranske/Workflows/commit/a7bea98803b51d5354f6aac1111c71c5c0373ec7))
* **keepalive:** enforce pause/needs-human guardrails in the loop + level-based sweep ([#2267](https://github.com/stranske/Workflows/issues/2267)) ([#2283](https://github.com/stranske/Workflows/issues/2283)) ([b27df78](https://github.com/stranske/Workflows/commit/b27df78d2b5f28b833f1feefacd91a49d6d5ffeb))
* **maint:** automate fresh-consumer bootstrap GitHub-settings toggles ([#2170](https://github.com/stranske/Workflows/issues/2170)) ([#2171](https://github.com/stranske/Workflows/issues/2171)) ([31cd968](https://github.com/stranske/Workflows/commit/31cd968f3afaf9dc5d72de35afc59ce5b5fff36f))
* register stranske/learning-management-system as first-party consumer ([#2156](https://github.com/stranske/Workflows/issues/2156)) ([a0354c3](https://github.com/stranske/Workflows/commit/a0354c32b35a7c8650a0c5a68cd6775560a794d5))
* **repo-review:** cycle-bind blanket approvals (stale-feedback guard) ([#2272](https://github.com/stranske/Workflows/issues/2272) core) ([#2285](https://github.com/stranske/Workflows/issues/2285)) ([d2488e5](https://github.com/stranske/Workflows/commit/d2488e56fd4cb6838155c05453c6892d300f528b))
* **test:** add bot comment handler fixture coverage ([#2047](https://github.com/stranske/Workflows/issues/2047)) ([9bea92b](https://github.com/stranske/Workflows/commit/9bea92b2a0820719f459e751a448736a1e264704))
* **test:** add contract fixtures for reusable-10-ci-python inputs and artifacts ([#2055](https://github.com/stranske/Workflows/issues/2055)) ([63dc635](https://github.com/stranske/Workflows/commit/63dc635bdd6f9efdcfa44b7f790838004157119b))
* **test:** add fixture coverage for maint-50 tool-version parsing ([#2054](https://github.com/stranske/Workflows/issues/2054)) ([7364038](https://github.com/stranske/Workflows/commit/7364038c84ca597d9d0c8d068e926ba77bc651fd))
* **test:** add issue intake import fixtures ([#2053](https://github.com/stranske/Workflows/issues/2053)) ([6f96675](https://github.com/stranske/Workflows/commit/6f966752317b523305d36dbc3422353852cbef78))
* validate agent registry capacity blocks ([#2353](https://github.com/stranske/Workflows/issues/2353)) ([7d01d66](https://github.com/stranske/Workflows/commit/7d01d669128891cc3257da98e0098752b8a3dd80))
* wire agent-event-eligibility into 8 event-no-op-gate workflows ([#2003](https://github.com/stranske/Workflows/issues/2003)) ([6132c28](https://github.com/stranske/Workflows/commit/6132c28b6a9daef62e4a36f5abda716b1be67b48))
* wire artifact-cache into workflows ([#2042](https://github.com/stranske/Workflows/issues/2042)) ([ba538b0](https://github.com/stranske/Workflows/commit/ba538b0ef3c6f5a323c2fc8ff1ce633b1de25a71))
* wire issue-pr-context-assembly into 5 workflows ([#2026](https://github.com/stranske/Workflows/issues/2026)) ([fdb4c0f](https://github.com/stranske/Workflows/commit/fdb4c0f7ba1b54b7965212c3d27796a8bd640e99))
* wire path-classifier into 4 first-party CI gate workflows (Workflows-side) ([#2001](https://github.com/stranske/Workflows/issues/2001)) ([0e0674d](https://github.com/stranske/Workflows/commit/0e0674d28914e6aab3b434619a8a1d9eecdce149))
* wire reusable-ci-scope into 4 reusable-CI workflows ([#2043](https://github.com/stranske/Workflows/issues/2043)) ([c5c29ac](https://github.com/stranske/Workflows/commit/c5c29acf03a96b7f81ed5919b5d646d33f52e929))
* wire runner library into workflows ([#2027](https://github.com/stranske/Workflows/issues/2027)) ([f12a97b](https://github.com/stranske/Workflows/commit/f12a97b1bbbe684b20eb07c892100b63ce4e38b0))
* wire shared verifier config ([#2041](https://github.com/stranske/Workflows/issues/2041)) ([6bfb733](https://github.com/stranske/Workflows/commit/6bfb733d277a8132c5f1b2b98a77740c2906400e))
* wire state-fingerprint into 6 unchanged-state-skip workflows ([#2002](https://github.com/stranske/Workflows/issues/2002)) ([98f18b8](https://github.com/stranske/Workflows/commit/98f18b8cb57e94ee34ed9a00344a1e3d8a02abd2))
* wire sync-tracker-state library into sync workflows ([#2025](https://github.com/stranske/Workflows/issues/2025)) ([129cfc0](https://github.com/stranske/Workflows/commit/129cfc00ee80ee14ca0860e7fe1a573435653ebc))


### Bug Fixes

* add artifact cache consumer template ([f870067](https://github.com/stranske/Workflows/commit/f87006724d2e6f588038d315f4d3ea23bf00c16d))
* add artifact cache consumer template ([ada487e](https://github.com/stranske/Workflows/commit/ada487ed1410dc7a0fcb395186504cf08971880b))
* address Collab Admin sync review blockers ([8ac4b6f](https://github.com/stranske/Workflows/commit/8ac4b6f73d03ff7d98bd126c20e52e574c38a946))
* address consumer sync review feedback ([9c68799](https://github.com/stranske/Workflows/commit/9c687996e48384e41529dbffb25ac37d0d14f63c))
* address current sync review blockers ([d9a92a4](https://github.com/stranske/Workflows/commit/d9a92a4ff0545eff99b7bf7aada93c6cfbbfaea6))
* address current sync review blockers ([38d53d3](https://github.com/stranske/Workflows/commit/38d53d35018cab2c6352ce5910ec0d2514b45f55))
* address final sync review debt ([#2069](https://github.com/stranske/Workflows/issues/2069)) ([b944e1c](https://github.com/stranske/Workflows/commit/b944e1c6ae70e10fbc612d543957e524b09785fc))
* address refreshed sync review blockers ([#1945](https://github.com/stranske/Workflows/issues/1945)) ([f896bcb](https://github.com/stranske/Workflows/commit/f896bcbf71356eb95128062f53c1a8ccd7bae9d5))
* address replacement sync review blockers ([#2060](https://github.com/stranske/Workflows/issues/2060)) ([e09cfbb](https://github.com/stranske/Workflows/commit/e09cfbb411eabab32448e148ba491675d40e0f22))
* address replacement sync review debt ([3990dcb](https://github.com/stranske/Workflows/commit/3990dcbc47af3ddf1528d69373776744e8cf880c))
* address replacement sync review debt ([12c598a](https://github.com/stranske/Workflows/commit/12c598ad5be15b7e08da0eb44182978e8d0cf87a))
* address sync helper review debt ([50ad3bc](https://github.com/stranske/Workflows/commit/50ad3bca0d53b081e743f2603444ed2888d692e6))
* address sync helper review debt ([45e0058](https://github.com/stranske/Workflows/commit/45e00580ea8e59626e59dea71b0a41bb84959512))
* address sync review automation debt ([#2062](https://github.com/stranske/Workflows/issues/2062)) ([1339094](https://github.com/stranske/Workflows/commit/1339094087e2552adb4be8fc19391a65f6a6dc25))
* address sync review blockers ([#2058](https://github.com/stranske/Workflows/issues/2058)) ([2f3ae1d](https://github.com/stranske/Workflows/commit/2f3ae1dfdacf716ca9d39be9cc05160190765bf0))
* address sync review blockers ([#2059](https://github.com/stranske/Workflows/issues/2059)) ([8b12c11](https://github.com/stranske/Workflows/commit/8b12c11376e4c87f0f3def88c8b34c302d5c4b5a))
* address sync review feedback ([a3b2043](https://github.com/stranske/Workflows/commit/a3b2043b02fb08f2c1dc60f62ff168ea2509cf5e))
* address sync review feedback ([c8253fb](https://github.com/stranske/Workflows/commit/c8253fbc3e10f8a3a74e1b79dce7dd05b54caf80))
* address sync review feedback ([b975c90](https://github.com/stranske/Workflows/commit/b975c900bcb4fa40d9ab04ad6cf78485f7933469))
* address sync review follow-ups ([#2119](https://github.com/stranske/Workflows/issues/2119)) ([f3098b7](https://github.com/stranske/Workflows/commit/f3098b759f619007b4850f52956ef7525273f651))
* address sync review followups ([#2063](https://github.com/stranske/Workflows/issues/2063)) ([be246c1](https://github.com/stranske/Workflows/commit/be246c17ba7041107c4a0fc5c4cf6e6ccaf46505))
* address sync review helper feedback ([#2040](https://github.com/stranske/Workflows/issues/2040)) ([5f2cdce](https://github.com/stranske/Workflows/commit/5f2cdcefbc90142e95a564351f84900315915214))
* address sync review rerun blockers ([598469d](https://github.com/stranske/Workflows/commit/598469d200e8498c131c169d7d319abeaa2c4036))
* address sync review rerun blockers ([186176a](https://github.com/stranske/Workflows/commit/186176ae9398873d41e1bc1781aade98b93ccfbc))
* address sync review source blockers ([#1940](https://github.com/stranske/Workflows/issues/1940)) ([3546ba5](https://github.com/stranske/Workflows/commit/3546ba58036e097e10202e05d49ac20ca6d860d5))
* address sync review source context regressions ([#1957](https://github.com/stranske/Workflows/issues/1957)) ([aae9aaf](https://github.com/stranske/Workflows/commit/aae9aaf0f5abb9041cdf29cd628d89bc53addd73))
* address sync source review blockers ([#1941](https://github.com/stranske/Workflows/issues/1941)) ([e8b35a3](https://github.com/stranske/Workflows/commit/e8b35a3c9216220c2f00dd01de6803798c9785f8))
* align autofix tool pin ownership ([#1971](https://github.com/stranske/Workflows/issues/1971)) ([f185e71](https://github.com/stranske/Workflows/commit/f185e71e4672169088c37a5a16132587045a21ba))
* align integration ruff pin ([#2459](https://github.com/stranske/Workflows/issues/2459)) ([4753392](https://github.com/stranske/Workflows/commit/47533926c027012a1feec805689eeabb296ce9c0))
* align weekly metrics review contracts ([31af196](https://github.com/stranske/Workflows/commit/31af196c0530471372ed3ce6c5740caba0bf40fb))
* allow post ci summary path execution ([a03c6ff](https://github.com/stranske/Workflows/commit/a03c6ff48a237a1725df2f34ed0a44d978e70e41))
* allow post ci summary path execution ([5e0c177](https://github.com/stranske/Workflows/commit/5e0c177293ff5e0e67f28a8a96e34b512bd2952f))
* **app-baseline-kit:** ship PEP 561 py.typed marker ([#2204](https://github.com/stranske/Workflows/issues/2204)) ([13f9488](https://github.com/stranske/Workflows/commit/13f94883220bbfb0ca69a4666fb44a49e0ae8172))
* **autofix:** remove invalid workflow_job trigger from consumer template ([#2111](https://github.com/stranske/Workflows/issues/2111)) ([9c0b8fe](https://github.com/stranske/Workflows/commit/9c0b8fe56a3ae867ab8b704675ed1c6f4e683a56))
* avoid packaged test submodule masking ([29b5a38](https://github.com/stranske/Workflows/commit/29b5a38c8206e6de9b2f054744252ef885ad61c2))
* **backplane:** conformance gate skips on missing run envelope ([a16f3c4](https://github.com/stranske/Workflows/commit/a16f3c41e0ce8d22a42711c0dbf7a757599411db))
* bound coverage guard artifact discovery ([#2166](https://github.com/stranske/Workflows/issues/2166)) ([f264f8f](https://github.com/stranske/Workflows/commit/f264f8f4d2e56d46597f6eb9d404ff8153108476))
* bump claude code review action ([#2084](https://github.com/stranske/Workflows/issues/2084)) ([3365ea9](https://github.com/stranske/Workflows/commit/3365ea99cf254fdbe7ec244041a32209cbf42dd9))
* bump claude code review action ([#2147](https://github.com/stranske/Workflows/issues/2147)) ([8748c0b](https://github.com/stranske/Workflows/commit/8748c0b2c7e5854627469cc9073bae160c596fc7))
* bump Codex CLI for gpt-5.5 runs ([e84cd3d](https://github.com/stranske/Workflows/commit/e84cd3dbfc1af85333e6956c4b1f8186f0b7dafa))
* bump shared consumer workflow actions ([#2146](https://github.com/stranske/Workflows/issues/2146)) ([42b3291](https://github.com/stranske/Workflows/commit/42b3291c7a2f2d4b42c7e86116f319ca7d758170))
* bump shared llm dependency pins ([#2149](https://github.com/stranske/Workflows/issues/2149)) ([a450c06](https://github.com/stranske/Workflows/commit/a450c067ee36f630e3c12f45f932ea1cabea9cfc))
* bump synced Claude Code action pin ([#1970](https://github.com/stranske/Workflows/issues/1970)) ([05403e0](https://github.com/stranske/Workflows/commit/05403e0d20069547296171cad4951f8a9b815c1c))
* bump workflow llm anthropic pin ([#2061](https://github.com/stranske/Workflows/issues/2061)) ([7305a59](https://github.com/stranske/Workflows/commit/7305a59b70c54dc97b06bf328e5dd5a6a807e318))
* carry forward sync review followups ([#2117](https://github.com/stranske/Workflows/issues/2117)) ([aa5fca7](https://github.com/stranske/Workflows/commit/aa5fca74c8cf97d74d6847359c580925402f1080))
* cast ci triage llm clients ([#2439](https://github.com/stranske/Workflows/issues/2439)) ([0619452](https://github.com/stranske/Workflows/commit/061945267375b07e3af048440ee9bd1802a825d1))
* centralize checklist placeholder handling ([75c8462](https://github.com/stranske/Workflows/commit/75c8462e543d885f5a398a6d2e47d0767dd61018))
* clarify embedding provider import errors ([4f80749](https://github.com/stranske/Workflows/commit/4f80749627cee044886040427f6f0b1a6a1dbd8a))
* clear stale human blockers on keepalive success ([b01968e](https://github.com/stranske/Workflows/commit/b01968e878c83c83c949e894de5c64c0b4bfb48b))
* close remaining sync review debt ([#2065](https://github.com/stranske/Workflows/issues/2065)) ([bbb552d](https://github.com/stranske/Workflows/commit/bbb552da057ae61d4473d43c4e9305cbed1aabf2))
* collect priority weekly artifacts from producers ([#1946](https://github.com/stranske/Workflows/issues/1946)) ([559c763](https://github.com/stranske/Workflows/commit/559c76326138b8e3fc9720d212747bbe2556ea3f))
* complete metrics NDJSON parser consolidation ([7d1021d](https://github.com/stranske/Workflows/commit/7d1021db9485662bc1bec8db77a43a4229f7773a))
* consolidate 4 local _read_ndjson copies to canonical ndjson_parser ([#2340](https://github.com/stranske/Workflows/issues/2340)) ([c850cbf](https://github.com/stranske/Workflows/commit/c850cbf57ac1f2fa6808cc2ba54c0fa3823523d8))
* count LangSmith trace URL coverage ([#2124](https://github.com/stranske/Workflows/issues/2124)) ([a616da4](https://github.com/stranske/Workflows/commit/a616da4b1f32ae745f1fc2e12da7c7f4cabf5960))
* **cursor:** default cursor-agent to --model auto (stop gpt-5.5 Max API burn) ([#2381](https://github.com/stranske/Workflows/issues/2381)) ([4afc44f](https://github.com/stranske/Workflows/commit/4afc44f33f046597179d66097473897bc05d732f))
* **deps:** regenerate stale requirements.lock + reconcile pytest pin ([#2404](https://github.com/stranske/Workflows/issues/2404)) ([4e5f6fa](https://github.com/stranske/Workflows/commit/4e5f6fa38b5a6dc56656b5b1079d97229b549ad8))
* detect workflow sync feedback context ([#2032](https://github.com/stranske/Workflows/issues/2032)) ([8226332](https://github.com/stranske/Workflows/commit/8226332fd9e28145d7c2440ec3a464357a3901f4))
* dispose draft keepalive PRs ([42dcbe8](https://github.com/stranske/Workflows/commit/42dcbe8341656e395a224af981a22d19feb5f50f))
* dispose draft keepalive PRs ([7b0d88b](https://github.com/stranske/Workflows/commit/7b0d88bf8097cf85faf58f62ce3fc123a6f945b3))
* **docs:** register agents-keepalive-sweep.yml in workflow inventories + EXPECTED_NAMES ([#2286](https://github.com/stranske/Workflows/issues/2286)) ([c22c889](https://github.com/stranske/Workflows/commit/c22c889a637275fb101de7bceee332b0e2490100))
* drop placeholder checklist rows ([f6cea45](https://github.com/stranske/Workflows/commit/f6cea4550208687bf62561c35d186840f09b7e82))
* enforce Health 74 template drift guard ([#2358](https://github.com/stranske/Workflows/issues/2358)) ([88d7850](https://github.com/stranske/Workflows/commit/88d785032302e8cc663cd096f5bea47a85f403b7)), closes [#2344](https://github.com/stranske/Workflows/issues/2344)
* fall back to assembled claude prompt path ([#2067](https://github.com/stranske/Workflows/issues/2067)) ([84e7196](https://github.com/stranske/Workflows/commit/84e71963921e3e703f7e07fb90e991f7a3a6b205))
* finaliseSkip writes skip-count marker comment (issue [#2325](https://github.com/stranske/Workflows/issues/2325)) ([#2332](https://github.com/stranske/Workflows/issues/2332)) ([b5a326b](https://github.com/stranske/Workflows/commit/b5a326b0516f3c3b6b3773406208f2c5698143d9))
* group runtime dependency bumps ([7c07a3a](https://github.com/stranske/Workflows/commit/7c07a3ada881a542e10d94247013975f4889a854))
* group workflow llm dependency pins ([#2083](https://github.com/stranske/Workflows/issues/2083)) ([c6f2c49](https://github.com/stranske/Workflows/commit/c6f2c49d13a000bc69b9f7015ce80566cddc083b))
* **guard:** allow Wave 0 deprecated-workflow removals through Health 45 guard ([#2007](https://github.com/stranske/Workflows/issues/2007)) ([9a87e88](https://github.com/stranske/Workflows/commit/9a87e88315550c8f246817bb77e665f6d6c9d267))
* harden issue PR context marker decoding ([fd74ac9](https://github.com/stranske/Workflows/commit/fd74ac90fc51c23d4df0b7666622c6ac2688dbcb))
* harden pytest config discovery ([#2227](https://github.com/stranske/Workflows/issues/2227)) ([2a89714](https://github.com/stranske/Workflows/commit/2a89714b84903864def14a373de040147089c63d))
* harden pytest config pythonpath detection ([#2231](https://github.com/stranske/Workflows/issues/2231)) ([60ddb56](https://github.com/stranske/Workflows/commit/60ddb5615a7f1eabce1c5a52e3d0ee6df96ce1c3))
* harden sync review context storage ([3ec58b7](https://github.com/stranske/Workflows/commit/3ec58b79c2d54b0c3c13b9ba64ddc05fb541af17))
* harden sync review source fixes ([3156439](https://github.com/stranske/Workflows/commit/3156439a64571bde3e8a9ba655fb2b00b92a0849))
* harden synced dependency tooling ([08efd8a](https://github.com/stranske/Workflows/commit/08efd8ad97f9040a2db12c9167fda66648e30693))
* harden synced metrics parser ([5646eec](https://github.com/stranske/Workflows/commit/5646eec72d8a26c1bb053d602c977153c74cfadc))
* harden synced metrics parser ([4590511](https://github.com/stranske/Workflows/commit/459051114fd11b1a930ea04d0344e69dbad7f359))
* harden synced post-ci helpers ([#2433](https://github.com/stranske/Workflows/issues/2433)) ([adcfb62](https://github.com/stranske/Workflows/commit/adcfb6297a1243e1282eefc107e86fe2c3fe8a32))
* harden synced runner helpers ([#2044](https://github.com/stranske/Workflows/issues/2044)) ([2e359bb](https://github.com/stranske/Workflows/commit/2e359bbf806cd2871d608dc10475e3b2d2d81dcb))
* harden tracker matching and eligibility checkout ([#2121](https://github.com/stranske/Workflows/issues/2121)) ([40d5594](https://github.com/stranske/Workflows/commit/40d5594478a15aaa02c86d80d17ab5a243b0a7c6))
* **health-74:** re-baseline 7 stale template-drift allowlist entries ([#2397](https://github.com/stranske/Workflows/issues/2397)) ([f6378d5](https://github.com/stranske/Workflows/commit/f6378d53a36192ee1a17c9588be7c67a5b5df18c))
* ignore test helper modules in dependency sync ([#2221](https://github.com/stranske/Workflows/issues/2221)) ([221a83f](https://github.com/stranske/Workflows/commit/221a83f7799169d25da52aff4e26b1c82b103bd4))
* include manifest path in contract load errors ([#2218](https://github.com/stranske/Workflows/issues/2218)) ([0833781](https://github.com/stranske/Workflows/commit/083378150435ce77df939ce9d3a5274029084ccf))
* infer agent from branch before falling back to default ([91fda11](https://github.com/stranske/Workflows/commit/91fda1154140ed40fc5d195fe4c1e406e5263e72))
* **integration:** sync pytest template pin ([#2432](https://github.com/stranske/Workflows/issues/2432)) ([c9890a4](https://github.com/stranske/Workflows/commit/c9890a41ccd38bb89c0bdd3bf776c77d6f707d20))
* **issue-pr-context:** floor token estimate at chars/4 to honor budget on compressible inputs ([#2035](https://github.com/stranske/Workflows/issues/2035)) ([14712a7](https://github.com/stranske/Workflows/commit/14712a74486e8cc0325e7a818896dd75b32865ec))
* keep autofix pins out of template sync ([4a242d0](https://github.com/stranske/Workflows/commit/4a242d0dee51ed00e3a271e3441af475ffbb0597))
* keep dev tool sync pins exact ([#2438](https://github.com/stranske/Workflows/issues/2438)) ([2e6a216](https://github.com/stranske/Workflows/commit/2e6a216df056fddbea5fbb91171288137485fb4c))
* keep OpenAI embedding api key runtime-compatible ([d6671de](https://github.com/stranske/Workflows/commit/d6671de8acc0e2116ff750242503d71abeed5e5f))
* keep OpenAI embedding api key runtime-compatible ([ed2b6d1](https://github.com/stranske/Workflows/commit/ed2b6d12b00eb2ba419ca562744195e03132f44b))
* keep OpenAI embedding key typed ([dac84c9](https://github.com/stranske/Workflows/commit/dac84c9ea5fb5a3269de9ce10caa134d16f57886))
* keep packaged test helper detection ([f375fd1](https://github.com/stranske/Workflows/commit/f375fd1c92f6cb0569f4c793dd1885eb49e698f2))
* keep synced metrics script self-contained ([6456318](https://github.com/stranske/Workflows/commit/6456318693452d93e6e4be49edb4f82ba62e883a))
* keep synced metrics script self-contained ([ca668dd](https://github.com/stranske/Workflows/commit/ca668dd1d60b54742ef3a94edfa96b7ef857e648))
* keepalive no-checklist handling + state-fingerprint 401/403 fallback ([#2010](https://github.com/stranske/Workflows/issues/2010)) ([3e95db2](https://github.com/stranske/Workflows/commit/3e95db222c008dacb5eedb7f74d5c6c288bf494b))
* **keepalive:** bound completed run-cap lookback ([#2322](https://github.com/stranske/Workflows/issues/2322)) ([0af9af7](https://github.com/stranske/Workflows/commit/0af9af7babd27ce1c5e3664149f610b83f9e12f6))
* **keepalive:** honor dry-run for post-work mutations ([#2269](https://github.com/stranske/Workflows/issues/2269)) ([#2293](https://github.com/stranske/Workflows/issues/2293)) ([d82b31b](https://github.com/stranske/Workflows/commit/d82b31b2a72d33635fda5c9f456f2decd8c78dff))
* **keepalive:** normaliseConfig preserves verifier_agent / progress_review_threshold / complete_gate_failure_rounds ([#2329](https://github.com/stranske/Workflows/issues/2329)) ([72e7551](https://github.com/stranske/Workflows/commit/72e75514601b68e2e8c7105c987d31da8bc5db4c))
* **langsmith:** stop zero-signal dashboard churn ([#2273](https://github.com/stranske/Workflows/issues/2273)) ([f5fcb08](https://github.com/stranske/Workflows/commit/f5fcb088dbca9cadd5ac0292e8b1dcfc0fc10ee0))
* **maint-65:** add idempotent label docs sync tests ([#1992](https://github.com/stranske/Workflows/issues/1992)) ([d5fd721](https://github.com/stranske/Workflows/commit/d5fd721f4039f5c4222cf03167d6db358560a3cc))
* **maint-69:** open ops issue on sync failure ([#1977](https://github.com/stranske/Workflows/issues/1977)) ([256b29c](https://github.com/stranske/Workflows/commit/256b29ca07a2b8fd6f566f55097eabb674457f5b))
* **maint:** use published action versions in bootstrap workflow ([edf3125](https://github.com/stranske/Workflows/commit/edf3125455a1241f22f19042d43f2944144920f1))
* narrow workflow sync acceptance markers ([68841e0](https://github.com/stranske/Workflows/commit/68841e01bead5fe8d60e9fb4270b8865cb9def5f))
* narrow workflow sync acceptance markers ([01a009b](https://github.com/stranske/Workflows/commit/01a009b5d156fa17216d00d616909020fe69299e))
* pass OpenAI embeddings api key as SecretStr ([7761664](https://github.com/stranske/Workflows/commit/77616646727b5ff8a96e3ce74a8f19ecaff71502))
* pass OpenAI embeddings api key as SecretStr ([aa6f19a](https://github.com/stranske/Workflows/commit/aa6f19a0022e396aa2131cc4a78d77dcbfe320f6))
* pass OpenAI embeddings api key as string ([#2255](https://github.com/stranske/Workflows/issues/2255)) ([ee3ef5a](https://github.com/stranske/Workflows/commit/ee3ef5a07526baae974431e9fd40ad4a32895ed9))
* pass OpenAI embeddings api key correctly ([#2253](https://github.com/stranske/Workflows/issues/2253)) ([220e4d5](https://github.com/stranske/Workflows/commit/220e4d503270402f9ab647f40359b9ea770308d9))
* pass PR number to fingerprint persistence ([8daf535](https://github.com/stranske/Workflows/commit/8daf535b83dba502dfd0a290417f4856456bb536))
* pin reusable ci workflows checkout ref ([#2068](https://github.com/stranske/Workflows/issues/2068)) ([1495e2d](https://github.com/stranske/Workflows/commit/1495e2d71e292708d5b41da7cb6cec4f8f806ebd))
* prefer gpt-5.5 for chatgpt codex runs ([#2239](https://github.com/stranske/Workflows/issues/2239)) ([b88c06d](https://github.com/stranske/Workflows/commit/b88c06d19ecf49c441a01560aae61fe10a679b50))
* preserve label-only tracker matching ([#2120](https://github.com/stranske/Workflows/issues/2120)) ([f5e74e0](https://github.com/stranske/Workflows/commit/f5e74e0f1cdf95e8d237d12cdc63bbf53f1f6439))
* preserve metrics after partial parse errors ([44d51b7](https://github.com/stranske/Workflows/commit/44d51b72f58af2242821fae89108ea2c8d4d2d2c))
* preserve metrics after partial parse errors ([088fd4f](https://github.com/stranske/Workflows/commit/088fd4f8bd40479ac83452833a7442a4e4f30eb8))
* read pytest pythonpath configs ([#2226](https://github.com/stranske/Workflows/issues/2226)) ([1889240](https://github.com/stranske/Workflows/commit/18892408ec48b75a020f49435add3abec4be57c0))
* refine packaged test module detection ([#2225](https://github.com/stranske/Workflows/issues/2225)) ([d0a03fc](https://github.com/stranske/Workflows/commit/d0a03fccf2d7417ee2f6dd1179b0ad9cf42a39c1))
* refine test helper dependency detection ([#2222](https://github.com/stranske/Workflows/issues/2222)) ([edca117](https://github.com/stranske/Workflows/commit/edca1176fcce7cbb661e8b639c6f891863d460af))
* require coverage artifacts for coverage guard run ([#2164](https://github.com/stranske/Workflows/issues/2164)) ([c3f0074](https://github.com/stranske/Workflows/commit/c3f00747347439f9bc6f023734df6f8b7aa682c9))
* require tracker identity markers ([#2050](https://github.com/stranske/Workflows/issues/2050)) ([b68d433](https://github.com/stranske/Workflows/commit/b68d433a1f21a6bf420d98ccfad0c650606febb8))
* resolve pythonpath review debt ([#2232](https://github.com/stranske/Workflows/issues/2232)) ([b5491d8](https://github.com/stranske/Workflows/commit/b5491d83a1ef746a37e085ac8a6a80dc2ad62949))
* resolve remaining sync review debt ([6d24b9a](https://github.com/stranske/Workflows/commit/6d24b9a0fd855df3bcec9c55b9fbcd5e26fce02f))
* resolve reusable CI helper checkouts to the pinned ref ([#2346](https://github.com/stranske/Workflows/issues/2346)) ([901210f](https://github.com/stranske/Workflows/commit/901210fe0b09dec38d43c0756cc34c0dd1235330))
* resolve sync helper review debt ([610531f](https://github.com/stranske/Workflows/commit/610531f9d9f2892d22ae5b67df31d05ab3435e98))
* resolve sync helper review debt ([b683275](https://github.com/stranske/Workflows/commit/b683275a9a32a1b8253fc620f9ed3c7584532322))
* resolve sync review followup markers ([c2065bd](https://github.com/stranske/Workflows/commit/c2065bdf597d9e9c08e3cb59a15cd88db4686443))
* resolve sync tracker review debt ([e863c86](https://github.com/stranske/Workflows/commit/e863c860e6d4fffdf2863adf489ae914ad6e3306))
* resolve sync tracker review debt ([bb4d1b9](https://github.com/stranske/Workflows/commit/bb4d1b95248c758f62874494bc115639ed1c7ea8))
* resolve synced API client review debt ([#2250](https://github.com/stranske/Workflows/issues/2250)) ([47cc9bb](https://github.com/stranske/Workflows/commit/47cc9bbc8365faa6f0c7869fd64c1e69a6eda20d))
* resolve synced review debt ([#2248](https://github.com/stranske/Workflows/issues/2248)) ([28ef54c](https://github.com/stranske/Workflows/commit/28ef54ccfac96ef4899536d18eb5b76f6563b29f))
* resolve synced script type hygiene ([551f804](https://github.com/stranske/Workflows/commit/551f804fa083ed5003866b4a391ded2379d05835))
* resolve synced typecheck and gate summary failures ([c989974](https://github.com/stranske/Workflows/commit/c989974d7f676d3acbb6ccaf0e667afa6aca0184))
* resolve WORKFLOWS_STEWARD from env or module location in round2_runner ([#2331](https://github.com/stranske/Workflows/issues/2331)) ([6f80da4](https://github.com/stranske/Workflows/commit/6f80da4f87b9ff818b8fbaa86cce36dbba243058))
* retain langsmith fleet rollup artifact ([#2424](https://github.com/stranske/Workflows/issues/2424)) ([4744865](https://github.com/stranske/Workflows/commit/4744865dd6e59bcbaf6e43dd8e4ae8e9b1c136ce))
* route lock-held instructions to skip in keepalive worker gate ([#2330](https://github.com/stranske/Workflows/issues/2330)) ([af245c2](https://github.com/stranske/Workflows/commit/af245c261bf995439400564d4fccb0c4e97c9f3f))
* sanitize auto-pilot LangSmith env exports ([#2125](https://github.com/stranske/Workflows/issues/2125)) ([93a6c29](https://github.com/stranske/Workflows/commit/93a6c29c9fec486356cf5dd0a01db40177708efd))
* satisfy reusable ci scope mypy ([66e29b2](https://github.com/stranske/Workflows/commit/66e29b2a304168c228987840175c7df26ad0c45f))
* satisfy reusable ci scope mypy ([06166d9](https://github.com/stranske/Workflows/commit/06166d9c0dd483d037c66304a4c5c7abbfb97776))
* satisfy sync criterion ruff lint ([72e3bb4](https://github.com/stranske/Workflows/commit/72e3bb479439dbdbe8cd015608f74b24e07aad9e))
* satisfy sync criterion ruff lint ([ec518ad](https://github.com/stranske/Workflows/commit/ec518adbf5e29242eb50617bbd7c96fb83a1b30c))
* **security:** harden dependency bot actor checks ([#2429](https://github.com/stranske/Workflows/issues/2429)) ([5025c34](https://github.com/stranske/Workflows/commit/5025c34e7da551f266a462c6b644822d98c046e4))
* **selftest:** treat skipped zero-scenario runs as a clean pass ([#2307](https://github.com/stranske/Workflows/issues/2307)) ([a2c839a](https://github.com/stranske/Workflows/commit/a2c839aa3e3541272cb988485fe6a7c3c70d853b))
* simplify embedding provider model support ([#2252](https://github.com/stranske/Workflows/issues/2252)) ([476290c](https://github.com/stranske/Workflows/commit/476290c36aed3e2138298ba6fcb571368eeeac08))
* size round-2 subprocess timeout to full multi-turn budget ([#2334](https://github.com/stranske/Workflows/issues/2334)) ([8eb8a86](https://github.com/stranske/Workflows/commit/8eb8a86f78937299d69cc95504a1973c6f57d58f)), closes [#2326](https://github.com/stranske/Workflows/issues/2326)
* skip trip-planner vendored node modules sync ([#1969](https://github.com/stranske/Workflows/issues/1969)) ([809ee94](https://github.com/stranske/Workflows/commit/809ee94a1e15f0f65008fd6b2c838c22cb75559a))
* spawn agent in new session and use killpg to terminate process group ([#2333](https://github.com/stranske/Workflows/issues/2333)) ([6e7d3ab](https://github.com/stranske/Workflows/commit/6e7d3ab4465a0bdad12a9e46e10d4f43321fa108))
* sync gate summary helper to consumers ([#2427](https://github.com/stranske/Workflows/issues/2427)) ([dc55958](https://github.com/stranske/Workflows/commit/dc55958f8d7dd9eae35af202193df0d24be23eb0))
* sync integration dev tool pins ([#2436](https://github.com/stranske/Workflows/issues/2436)) ([f1babd5](https://github.com/stranske/Workflows/commit/f1babd519099c6705513b7b057b4fb72be45c013))
* sync reference pack helper to consumers ([d157bc1](https://github.com/stranske/Workflows/commit/d157bc1d800b30bf9b0da3d2927da1176342ed70))
* sync reference pack helper to consumers ([d2051ad](https://github.com/stranske/Workflows/commit/d2051ad8b2f401a0d313668e25d9ab3435611d26))
* **sync:** keep Template create-only workflows current ([a4968aa](https://github.com/stranske/Workflows/commit/a4968aaf2fff456b333f4874cd94e3f8b796ffa1))
* **sync:** manage docs/SETUP_CHECKLIST.md via the consumer sync manifest ([#2168](https://github.com/stranske/Workflows/issues/2168)) ([6c539be](https://github.com/stranske/Workflows/commit/6c539bea3232ae494d4d23f623a46ee5331965ad))
* **sync:** retire legacy consumer orchestrator ([#2163](https://github.com/stranske/Workflows/issues/2163)) ([08607f6](https://github.com/stranske/Workflows/commit/08607f6553ee4b376326c59385f0164b9c6f20f1))
* **templates:** add error_classifier.js to sparse-checkout in 5 consumer workflows ([#2398](https://github.com/stranske/Workflows/issues/2398)) ([07e521b](https://github.com/stranske/Workflows/commit/07e521b5044e75c746fbee37c8fc354ff083ecaf))
* **template:** unblock consumer-repo bootstrap (default_workflow_permissions, ci.yml pull_request trigger, guard allowlist) ([#2157](https://github.com/stranske/Workflows/issues/2157)) ([fe0dbbb](https://github.com/stranske/Workflows/commit/fe0dbbbbb2378c1f1cf22640d24ede4531ee84f7))
* type ci triage llm client ([#2437](https://github.com/stranske/Workflows/issues/2437)) ([7267107](https://github.com/stranske/Workflows/commit/726710701c872f70fb6d5325816e7ec862089097))
* unblock app baseline kit typecheck ([#2215](https://github.com/stranske/Workflows/issues/2215)) ([b902b42](https://github.com/stranske/Workflows/commit/b902b42fb1c8f19fcd1312115f23807508bc90f5))
* unblock dev version sync freshness reporting ([#1974](https://github.com/stranske/Workflows/issues/1974)) ([f9dbb10](https://github.com/stranske/Workflows/commit/f9dbb105cb3a639f83224500489fb7eb93155a2c))
* unblock renovate workflow updates ([#2426](https://github.com/stranske/Workflows/issues/2426)) ([dc781a8](https://github.com/stranske/Workflows/commit/dc781a85f1c12baa089f264e7fb25ea06b690857))
* unblock sync template gate failures ([#2217](https://github.com/stranske/Workflows/issues/2217)) ([6c97b27](https://github.com/stranske/Workflows/commit/6c97b27fb653923bd430cdd0f35ffdc27d00d95f))
* use canonical setup checklist maintenance link ([#2216](https://github.com/stranske/Workflows/issues/2216)) ([e2f4fde](https://github.com/stranske/Workflows/commit/e2f4fde21ac787772c8e9f4f8e551498bc543ade))
* use local eligibility action in workflows ([#2116](https://github.com/stranske/Workflows/issues/2116)) ([c5924e6](https://github.com/stranske/Workflows/commit/c5924e6ede6ca3e151e5d24dd09bd3986d9d0483))
* **verifier:** floor verdict at CONCERNS when CI failed on merge commit ([#2271](https://github.com/stranske/Workflows/issues/2271)) ([ec5fd58](https://github.com/stranske/Workflows/commit/ec5fd5862013c03c29f16e36d91bee45807f690a))
* **verifier:** include retry classifier in sparse checkouts ([c5ae1f5](https://github.com/stranske/Workflows/commit/c5ae1f5f7370504f74ee475b197117cb1824c739))
* **verifier:** pass checked PR number to reusable run ([e44246e](https://github.com/stranske/Workflows/commit/e44246ec1cdcfdccaf8c5e28ef7f42b87dce0ad4))
* **workflows:** error_classifier.js in root sparse-checkouts (+ green up the two pre-existing CI failures) ([#2402](https://github.com/stranske/Workflows/issues/2402)) ([494a262](https://github.com/stranske/Workflows/commit/494a2620485b7c18b3b77be62e329bb8504825d6))

## [1.14.0](https://github.com/stranske/Workflows/compare/v1.13.0...v1.14.0) (2026-06-18)


### Features

* **#2336:** add agent-stub garbage collector (prune_agent_stubs.py + maint-84) ([#2339](https://github.com/stranske/Workflows/issues/2339)) ([e43b361](https://github.com/stranske/Workflows/commit/e43b36147923303e27daca30d13ff2f8a0dbf8a4))
* add agent-event-eligibility composite action ([8c7c215](https://github.com/stranske/Workflows/commit/8c7c215cc2a88605684e357d7a53443dc07dcb3a))
* add artifact-cache composite action ([154d5a2](https://github.com/stranske/Workflows/commit/154d5a2e45a4d5428f4545d448a0d7a23a25e1fe))
* add deterministic docs-drift detector (scripts/check_docs_drift.py) ([#2416](https://github.com/stranske/Workflows/issues/2416)) ([c38cdd6](https://github.com/stranske/Workflows/commit/c38cdd6a0b27c60c9adf3d6ea3d2640084048d59))
* add issue-pr-context-assembly helper with token budget caps ([b0a0bc9](https://github.com/stranske/Workflows/commit/b0a0bc9eb5665d3013640157ccdd435eaf73e7bb))
* add path-classifier action ([#2000](https://github.com/stranske/Workflows/issues/2000)) ([c914b9a](https://github.com/stranske/Workflows/commit/c914b9ae05583862a9dcfad5982b4a754889852d))
* add release-please for automated releases ([#2408](https://github.com/stranske/Workflows/issues/2408)) ([4e380d1](https://github.com/stranske/Workflows/commit/4e380d18ed1825156ed6a308a5de3547f3ea47f2))
* add reusable-ci-scope helper for changed-input scenario selection ([6f8c388](https://github.com/stranske/Workflows/commit/6f8c388ef96a8275e101ac71d220dedcb10fe740))
* add Semgrep CE security scan (health-52-semgrep.yml) ([#2375](https://github.com/stranske/Workflows/issues/2375)) ([165f019](https://github.com/stranske/Workflows/commit/165f019bcc2bb4855dac00a7b39681ea3517f6c3))
* add shared runner library for prompt assembly + dispatch debounce ([#2024](https://github.com/stranske/Workflows/issues/2024)) ([cd18b3e](https://github.com/stranske/Workflows/commit/cd18b3e761d6483ec96a1d05a17b4712e5bb0ae3))
* add shared verifier config module ([#2038](https://github.com/stranske/Workflows/issues/2038)) ([7952540](https://github.com/stranske/Workflows/commit/7952540763fe342531e91b73eec1aea25eb28cde))
* add state-fingerprint shared helper for unchanged-state skip ([#1998](https://github.com/stranske/Workflows/issues/1998)) ([ac4b539](https://github.com/stranske/Workflows/commit/ac4b539c324c54ee8b53b0b57be389ee700413da))
* add sync-tracker-state shared library ([7e0c7ee](https://github.com/stranske/Workflows/commit/7e0c7eea16fe30b52124d75c86402616f747e242))
* add sync-tracker-state shared library ([89af857](https://github.com/stranske/Workflows/commit/89af8579f88c3ff7522780eb0ac85caf15d6f8d8))
* **agents:** add Cursor as a keepalive coding agent ([#2317](https://github.com/stranske/Workflows/issues/2317)) ([c505126](https://github.com/stranske/Workflows/commit/c50512601f8511951f2f8cb6549f8f33c94ec3b1))
* **agents:** add Gemini as a keepalive coding agent ([37aa314](https://github.com/stranske/Workflows/commit/37aa31432df0343c898056177c1d0be719ea4046))
* **agents:** wire agent:cursor into the autofix loop (Phase 1b) ([#2321](https://github.com/stranske/Workflows/issues/2321)) ([dbd9985](https://github.com/stranske/Workflows/commit/dbd998579752c0e06f4a429c418969c25430543e))
* **baseline-kit:** JSON/API response snapshot helper (api-snapshot modality) ([#2207](https://github.com/stranske/Workflows/issues/2207)) ([ea8ab51](https://github.com/stranske/Workflows/commit/ea8ab51fe05adb11087c29d0c669814ee50c39c9))
* **ci:** add maint-48 monthly docs-drift audit (seeds a scoped lane-actionable issue) ([#2367](https://github.com/stranske/Workflows/issues/2367)) ([d802198](https://github.com/stranske/Workflows/commit/d802198778bbfecf87904dbf1b4f079cf535959c))
* **ci:** add OpenSSF Scorecard report-only workflow ([#2376](https://github.com/stranske/Workflows/issues/2376)) ([#2377](https://github.com/stranske/Workflows/issues/2377)) ([d901069](https://github.com/stranske/Workflows/commit/d901069f322190b50a2b13540f539baadb267dc2))
* **ci:** add reusable cross-repo smoke workflow ([#2378](https://github.com/stranske/Workflows/issues/2378)) ([036af6c](https://github.com/stranske/Workflows/commit/036af6c05ac4d2f70e87bbd55c3cbaf2e8720220))
* extract auto-pilot transition logic ([#2051](https://github.com/stranske/Workflows/issues/2051)) ([a7bea98](https://github.com/stranske/Workflows/commit/a7bea98803b51d5354f6aac1111c71c5c0373ec7))
* **keepalive:** enforce pause/needs-human guardrails in the loop + level-based sweep ([#2267](https://github.com/stranske/Workflows/issues/2267)) ([#2283](https://github.com/stranske/Workflows/issues/2283)) ([b27df78](https://github.com/stranske/Workflows/commit/b27df78d2b5f28b833f1feefacd91a49d6d5ffeb))
* **maint:** automate fresh-consumer bootstrap GitHub-settings toggles ([#2170](https://github.com/stranske/Workflows/issues/2170)) ([#2171](https://github.com/stranske/Workflows/issues/2171)) ([31cd968](https://github.com/stranske/Workflows/commit/31cd968f3afaf9dc5d72de35afc59ce5b5fff36f))
* register stranske/learning-management-system as first-party consumer ([#2156](https://github.com/stranske/Workflows/issues/2156)) ([a0354c3](https://github.com/stranske/Workflows/commit/a0354c32b35a7c8650a0c5a68cd6775560a794d5))
* **repo-review:** cycle-bind blanket approvals (stale-feedback guard) ([#2272](https://github.com/stranske/Workflows/issues/2272) core) ([#2285](https://github.com/stranske/Workflows/issues/2285)) ([d2488e5](https://github.com/stranske/Workflows/commit/d2488e56fd4cb6838155c05453c6892d300f528b))
* **test:** add bot comment handler fixture coverage ([#2047](https://github.com/stranske/Workflows/issues/2047)) ([9bea92b](https://github.com/stranske/Workflows/commit/9bea92b2a0820719f459e751a448736a1e264704))
* **test:** add contract fixtures for reusable-10-ci-python inputs and artifacts ([#2055](https://github.com/stranske/Workflows/issues/2055)) ([63dc635](https://github.com/stranske/Workflows/commit/63dc635bdd6f9efdcfa44b7f790838004157119b))
* **test:** add fixture coverage for maint-50 tool-version parsing ([#2054](https://github.com/stranske/Workflows/issues/2054)) ([7364038](https://github.com/stranske/Workflows/commit/7364038c84ca597d9d0c8d068e926ba77bc651fd))
* **test:** add issue intake import fixtures ([#2053](https://github.com/stranske/Workflows/issues/2053)) ([6f96675](https://github.com/stranske/Workflows/commit/6f966752317b523305d36dbc3422353852cbef78))
* validate agent registry capacity blocks ([#2353](https://github.com/stranske/Workflows/issues/2353)) ([7d01d66](https://github.com/stranske/Workflows/commit/7d01d669128891cc3257da98e0098752b8a3dd80))
* wire agent-event-eligibility into 8 event-no-op-gate workflows ([#2003](https://github.com/stranske/Workflows/issues/2003)) ([6132c28](https://github.com/stranske/Workflows/commit/6132c28b6a9daef62e4a36f5abda716b1be67b48))
* wire artifact-cache into workflows ([#2042](https://github.com/stranske/Workflows/issues/2042)) ([ba538b0](https://github.com/stranske/Workflows/commit/ba538b0ef3c6f5a323c2fc8ff1ce633b1de25a71))
* wire issue-pr-context-assembly into 5 workflows ([#2026](https://github.com/stranske/Workflows/issues/2026)) ([fdb4c0f](https://github.com/stranske/Workflows/commit/fdb4c0f7ba1b54b7965212c3d27796a8bd640e99))
* wire path-classifier into 4 first-party CI gate workflows (Workflows-side) ([#2001](https://github.com/stranske/Workflows/issues/2001)) ([0e0674d](https://github.com/stranske/Workflows/commit/0e0674d28914e6aab3b434619a8a1d9eecdce149))
* wire reusable-ci-scope into 4 reusable-CI workflows ([#2043](https://github.com/stranske/Workflows/issues/2043)) ([c5c29ac](https://github.com/stranske/Workflows/commit/c5c29acf03a96b7f81ed5919b5d646d33f52e929))
* wire runner library into workflows ([#2027](https://github.com/stranske/Workflows/issues/2027)) ([f12a97b](https://github.com/stranske/Workflows/commit/f12a97b1bbbe684b20eb07c892100b63ce4e38b0))
* wire shared verifier config ([#2041](https://github.com/stranske/Workflows/issues/2041)) ([6bfb733](https://github.com/stranske/Workflows/commit/6bfb733d277a8132c5f1b2b98a77740c2906400e))
* wire state-fingerprint into 6 unchanged-state-skip workflows ([#2002](https://github.com/stranske/Workflows/issues/2002)) ([98f18b8](https://github.com/stranske/Workflows/commit/98f18b8cb57e94ee34ed9a00344a1e3d8a02abd2))
* wire sync-tracker-state library into sync workflows ([#2025](https://github.com/stranske/Workflows/issues/2025)) ([129cfc0](https://github.com/stranske/Workflows/commit/129cfc00ee80ee14ca0860e7fe1a573435653ebc))


### Bug Fixes

* add artifact cache consumer template ([f870067](https://github.com/stranske/Workflows/commit/f87006724d2e6f588038d315f4d3ea23bf00c16d))
* add artifact cache consumer template ([ada487e](https://github.com/stranske/Workflows/commit/ada487ed1410dc7a0fcb395186504cf08971880b))
* address Collab Admin sync review blockers ([8ac4b6f](https://github.com/stranske/Workflows/commit/8ac4b6f73d03ff7d98bd126c20e52e574c38a946))
* address consumer sync review feedback ([9c68799](https://github.com/stranske/Workflows/commit/9c687996e48384e41529dbffb25ac37d0d14f63c))
* address current sync review blockers ([d9a92a4](https://github.com/stranske/Workflows/commit/d9a92a4ff0545eff99b7bf7aada93c6cfbbfaea6))
* address current sync review blockers ([38d53d3](https://github.com/stranske/Workflows/commit/38d53d35018cab2c6352ce5910ec0d2514b45f55))
* address final sync review debt ([#2069](https://github.com/stranske/Workflows/issues/2069)) ([b944e1c](https://github.com/stranske/Workflows/commit/b944e1c6ae70e10fbc612d543957e524b09785fc))
* address refreshed sync review blockers ([#1945](https://github.com/stranske/Workflows/issues/1945)) ([f896bcb](https://github.com/stranske/Workflows/commit/f896bcbf71356eb95128062f53c1a8ccd7bae9d5))
* address replacement sync review blockers ([#2060](https://github.com/stranske/Workflows/issues/2060)) ([e09cfbb](https://github.com/stranske/Workflows/commit/e09cfbb411eabab32448e148ba491675d40e0f22))
* address replacement sync review debt ([3990dcb](https://github.com/stranske/Workflows/commit/3990dcbc47af3ddf1528d69373776744e8cf880c))
* address replacement sync review debt ([12c598a](https://github.com/stranske/Workflows/commit/12c598ad5be15b7e08da0eb44182978e8d0cf87a))
* address sync helper review debt ([50ad3bc](https://github.com/stranske/Workflows/commit/50ad3bca0d53b081e743f2603444ed2888d692e6))
* address sync helper review debt ([45e0058](https://github.com/stranske/Workflows/commit/45e00580ea8e59626e59dea71b0a41bb84959512))
* address sync review automation debt ([#2062](https://github.com/stranske/Workflows/issues/2062)) ([1339094](https://github.com/stranske/Workflows/commit/1339094087e2552adb4be8fc19391a65f6a6dc25))
* address sync review blockers ([#2058](https://github.com/stranske/Workflows/issues/2058)) ([2f3ae1d](https://github.com/stranske/Workflows/commit/2f3ae1dfdacf716ca9d39be9cc05160190765bf0))
* address sync review blockers ([#2059](https://github.com/stranske/Workflows/issues/2059)) ([8b12c11](https://github.com/stranske/Workflows/commit/8b12c11376e4c87f0f3def88c8b34c302d5c4b5a))
* address sync review feedback ([a3b2043](https://github.com/stranske/Workflows/commit/a3b2043b02fb08f2c1dc60f62ff168ea2509cf5e))
* address sync review feedback ([c8253fb](https://github.com/stranske/Workflows/commit/c8253fbc3e10f8a3a74e1b79dce7dd05b54caf80))
* address sync review feedback ([b975c90](https://github.com/stranske/Workflows/commit/b975c900bcb4fa40d9ab04ad6cf78485f7933469))
* address sync review follow-ups ([#2119](https://github.com/stranske/Workflows/issues/2119)) ([f3098b7](https://github.com/stranske/Workflows/commit/f3098b759f619007b4850f52956ef7525273f651))
* address sync review followups ([#2063](https://github.com/stranske/Workflows/issues/2063)) ([be246c1](https://github.com/stranske/Workflows/commit/be246c17ba7041107c4a0fc5c4cf6e6ccaf46505))
* address sync review helper feedback ([#2040](https://github.com/stranske/Workflows/issues/2040)) ([5f2cdce](https://github.com/stranske/Workflows/commit/5f2cdcefbc90142e95a564351f84900315915214))
* address sync review rerun blockers ([598469d](https://github.com/stranske/Workflows/commit/598469d200e8498c131c169d7d319abeaa2c4036))
* address sync review rerun blockers ([186176a](https://github.com/stranske/Workflows/commit/186176ae9398873d41e1bc1781aade98b93ccfbc))
* address sync review source blockers ([#1940](https://github.com/stranske/Workflows/issues/1940)) ([3546ba5](https://github.com/stranske/Workflows/commit/3546ba58036e097e10202e05d49ac20ca6d860d5))
* address sync review source context regressions ([#1957](https://github.com/stranske/Workflows/issues/1957)) ([aae9aaf](https://github.com/stranske/Workflows/commit/aae9aaf0f5abb9041cdf29cd628d89bc53addd73))
* address sync source review blockers ([#1941](https://github.com/stranske/Workflows/issues/1941)) ([e8b35a3](https://github.com/stranske/Workflows/commit/e8b35a3c9216220c2f00dd01de6803798c9785f8))
* align autofix tool pin ownership ([#1971](https://github.com/stranske/Workflows/issues/1971)) ([f185e71](https://github.com/stranske/Workflows/commit/f185e71e4672169088c37a5a16132587045a21ba))
* align integration ruff pin ([#2459](https://github.com/stranske/Workflows/issues/2459)) ([4753392](https://github.com/stranske/Workflows/commit/47533926c027012a1feec805689eeabb296ce9c0))
* align weekly metrics review contracts ([31af196](https://github.com/stranske/Workflows/commit/31af196c0530471372ed3ce6c5740caba0bf40fb))
* allow post ci summary path execution ([a03c6ff](https://github.com/stranske/Workflows/commit/a03c6ff48a237a1725df2f34ed0a44d978e70e41))
* allow post ci summary path execution ([5e0c177](https://github.com/stranske/Workflows/commit/5e0c177293ff5e0e67f28a8a96e34b512bd2952f))
* **app-baseline-kit:** ship PEP 561 py.typed marker ([#2204](https://github.com/stranske/Workflows/issues/2204)) ([13f9488](https://github.com/stranske/Workflows/commit/13f94883220bbfb0ca69a4666fb44a49e0ae8172))
* **autofix:** remove invalid workflow_job trigger from consumer template ([#2111](https://github.com/stranske/Workflows/issues/2111)) ([9c0b8fe](https://github.com/stranske/Workflows/commit/9c0b8fe56a3ae867ab8b704675ed1c6f4e683a56))
* avoid packaged test submodule masking ([29b5a38](https://github.com/stranske/Workflows/commit/29b5a38c8206e6de9b2f054744252ef885ad61c2))
* **backplane:** conformance gate skips on missing run envelope ([a16f3c4](https://github.com/stranske/Workflows/commit/a16f3c41e0ce8d22a42711c0dbf7a757599411db))
* bound coverage guard artifact discovery ([#2166](https://github.com/stranske/Workflows/issues/2166)) ([f264f8f](https://github.com/stranske/Workflows/commit/f264f8f4d2e56d46597f6eb9d404ff8153108476))
* bump claude code review action ([#2084](https://github.com/stranske/Workflows/issues/2084)) ([3365ea9](https://github.com/stranske/Workflows/commit/3365ea99cf254fdbe7ec244041a32209cbf42dd9))
* bump claude code review action ([#2147](https://github.com/stranske/Workflows/issues/2147)) ([8748c0b](https://github.com/stranske/Workflows/commit/8748c0b2c7e5854627469cc9073bae160c596fc7))
* bump Codex CLI for gpt-5.5 runs ([e84cd3d](https://github.com/stranske/Workflows/commit/e84cd3dbfc1af85333e6956c4b1f8186f0b7dafa))
* bump shared consumer workflow actions ([#2146](https://github.com/stranske/Workflows/issues/2146)) ([42b3291](https://github.com/stranske/Workflows/commit/42b3291c7a2f2d4b42c7e86116f319ca7d758170))
* bump shared llm dependency pins ([#2149](https://github.com/stranske/Workflows/issues/2149)) ([a450c06](https://github.com/stranske/Workflows/commit/a450c067ee36f630e3c12f45f932ea1cabea9cfc))
* bump synced Claude Code action pin ([#1970](https://github.com/stranske/Workflows/issues/1970)) ([05403e0](https://github.com/stranske/Workflows/commit/05403e0d20069547296171cad4951f8a9b815c1c))
* bump workflow llm anthropic pin ([#2061](https://github.com/stranske/Workflows/issues/2061)) ([7305a59](https://github.com/stranske/Workflows/commit/7305a59b70c54dc97b06bf328e5dd5a6a807e318))
* carry forward sync review followups ([#2117](https://github.com/stranske/Workflows/issues/2117)) ([aa5fca7](https://github.com/stranske/Workflows/commit/aa5fca74c8cf97d74d6847359c580925402f1080))
* cast ci triage llm clients ([#2439](https://github.com/stranske/Workflows/issues/2439)) ([0619452](https://github.com/stranske/Workflows/commit/061945267375b07e3af048440ee9bd1802a825d1))
* centralize checklist placeholder handling ([75c8462](https://github.com/stranske/Workflows/commit/75c8462e543d885f5a398a6d2e47d0767dd61018))
* clarify embedding provider import errors ([4f80749](https://github.com/stranske/Workflows/commit/4f80749627cee044886040427f6f0b1a6a1dbd8a))
* clear stale human blockers on keepalive success ([b01968e](https://github.com/stranske/Workflows/commit/b01968e878c83c83c949e894de5c64c0b4bfb48b))
* close remaining sync review debt ([#2065](https://github.com/stranske/Workflows/issues/2065)) ([bbb552d](https://github.com/stranske/Workflows/commit/bbb552da057ae61d4473d43c4e9305cbed1aabf2))
* collect priority weekly artifacts from producers ([#1946](https://github.com/stranske/Workflows/issues/1946)) ([559c763](https://github.com/stranske/Workflows/commit/559c76326138b8e3fc9720d212747bbe2556ea3f))
* complete metrics NDJSON parser consolidation ([7d1021d](https://github.com/stranske/Workflows/commit/7d1021db9485662bc1bec8db77a43a4229f7773a))
* consolidate 4 local _read_ndjson copies to canonical ndjson_parser ([#2340](https://github.com/stranske/Workflows/issues/2340)) ([c850cbf](https://github.com/stranske/Workflows/commit/c850cbf57ac1f2fa6808cc2ba54c0fa3823523d8))
* count LangSmith trace URL coverage ([#2124](https://github.com/stranske/Workflows/issues/2124)) ([a616da4](https://github.com/stranske/Workflows/commit/a616da4b1f32ae745f1fc2e12da7c7f4cabf5960))
* **cursor:** default cursor-agent to --model auto (stop gpt-5.5 Max API burn) ([#2381](https://github.com/stranske/Workflows/issues/2381)) ([4afc44f](https://github.com/stranske/Workflows/commit/4afc44f33f046597179d66097473897bc05d732f))
* **deps:** regenerate stale requirements.lock + reconcile pytest pin ([#2404](https://github.com/stranske/Workflows/issues/2404)) ([4e5f6fa](https://github.com/stranske/Workflows/commit/4e5f6fa38b5a6dc56656b5b1079d97229b549ad8))
* detect workflow sync feedback context ([#2032](https://github.com/stranske/Workflows/issues/2032)) ([8226332](https://github.com/stranske/Workflows/commit/8226332fd9e28145d7c2440ec3a464357a3901f4))
* dispose draft keepalive PRs ([42dcbe8](https://github.com/stranske/Workflows/commit/42dcbe8341656e395a224af981a22d19feb5f50f))
* dispose draft keepalive PRs ([7b0d88b](https://github.com/stranske/Workflows/commit/7b0d88bf8097cf85faf58f62ce3fc123a6f945b3))
* **docs:** register agents-keepalive-sweep.yml in workflow inventories + EXPECTED_NAMES ([#2286](https://github.com/stranske/Workflows/issues/2286)) ([c22c889](https://github.com/stranske/Workflows/commit/c22c889a637275fb101de7bceee332b0e2490100))
* drop placeholder checklist rows ([f6cea45](https://github.com/stranske/Workflows/commit/f6cea4550208687bf62561c35d186840f09b7e82))
* enforce Health 74 template drift guard ([#2358](https://github.com/stranske/Workflows/issues/2358)) ([88d7850](https://github.com/stranske/Workflows/commit/88d785032302e8cc663cd096f5bea47a85f403b7)), closes [#2344](https://github.com/stranske/Workflows/issues/2344)
* fall back to assembled claude prompt path ([#2067](https://github.com/stranske/Workflows/issues/2067)) ([84e7196](https://github.com/stranske/Workflows/commit/84e71963921e3e703f7e07fb90e991f7a3a6b205))
* finaliseSkip writes skip-count marker comment (issue [#2325](https://github.com/stranske/Workflows/issues/2325)) ([#2332](https://github.com/stranske/Workflows/issues/2332)) ([b5a326b](https://github.com/stranske/Workflows/commit/b5a326b0516f3c3b6b3773406208f2c5698143d9))
* group runtime dependency bumps ([7c07a3a](https://github.com/stranske/Workflows/commit/7c07a3ada881a542e10d94247013975f4889a854))
* group workflow llm dependency pins ([#2083](https://github.com/stranske/Workflows/issues/2083)) ([c6f2c49](https://github.com/stranske/Workflows/commit/c6f2c49d13a000bc69b9f7015ce80566cddc083b))
* **guard:** allow Wave 0 deprecated-workflow removals through Health 45 guard ([#2007](https://github.com/stranske/Workflows/issues/2007)) ([9a87e88](https://github.com/stranske/Workflows/commit/9a87e88315550c8f246817bb77e665f6d6c9d267))
* harden issue PR context marker decoding ([fd74ac9](https://github.com/stranske/Workflows/commit/fd74ac90fc51c23d4df0b7666622c6ac2688dbcb))
* harden pytest config discovery ([#2227](https://github.com/stranske/Workflows/issues/2227)) ([2a89714](https://github.com/stranske/Workflows/commit/2a89714b84903864def14a373de040147089c63d))
* harden pytest config pythonpath detection ([#2231](https://github.com/stranske/Workflows/issues/2231)) ([60ddb56](https://github.com/stranske/Workflows/commit/60ddb5615a7f1eabce1c5a52e3d0ee6df96ce1c3))
* harden sync review context storage ([3ec58b7](https://github.com/stranske/Workflows/commit/3ec58b79c2d54b0c3c13b9ba64ddc05fb541af17))
* harden sync review source fixes ([3156439](https://github.com/stranske/Workflows/commit/3156439a64571bde3e8a9ba655fb2b00b92a0849))
* harden synced dependency tooling ([08efd8a](https://github.com/stranske/Workflows/commit/08efd8ad97f9040a2db12c9167fda66648e30693))
* harden synced metrics parser ([5646eec](https://github.com/stranske/Workflows/commit/5646eec72d8a26c1bb053d602c977153c74cfadc))
* harden synced metrics parser ([4590511](https://github.com/stranske/Workflows/commit/459051114fd11b1a930ea04d0344e69dbad7f359))
* harden synced post-ci helpers ([#2433](https://github.com/stranske/Workflows/issues/2433)) ([adcfb62](https://github.com/stranske/Workflows/commit/adcfb6297a1243e1282eefc107e86fe2c3fe8a32))
* harden synced runner helpers ([#2044](https://github.com/stranske/Workflows/issues/2044)) ([2e359bb](https://github.com/stranske/Workflows/commit/2e359bbf806cd2871d608dc10475e3b2d2d81dcb))
* harden tracker matching and eligibility checkout ([#2121](https://github.com/stranske/Workflows/issues/2121)) ([40d5594](https://github.com/stranske/Workflows/commit/40d5594478a15aaa02c86d80d17ab5a243b0a7c6))
* **health-74:** re-baseline 7 stale template-drift allowlist entries ([#2397](https://github.com/stranske/Workflows/issues/2397)) ([f6378d5](https://github.com/stranske/Workflows/commit/f6378d53a36192ee1a17c9588be7c67a5b5df18c))
* ignore test helper modules in dependency sync ([#2221](https://github.com/stranske/Workflows/issues/2221)) ([221a83f](https://github.com/stranske/Workflows/commit/221a83f7799169d25da52aff4e26b1c82b103bd4))
* include manifest path in contract load errors ([#2218](https://github.com/stranske/Workflows/issues/2218)) ([0833781](https://github.com/stranske/Workflows/commit/083378150435ce77df939ce9d3a5274029084ccf))
* infer agent from branch before falling back to default ([91fda11](https://github.com/stranske/Workflows/commit/91fda1154140ed40fc5d195fe4c1e406e5263e72))
* **integration:** sync pytest template pin ([#2432](https://github.com/stranske/Workflows/issues/2432)) ([c9890a4](https://github.com/stranske/Workflows/commit/c9890a41ccd38bb89c0bdd3bf776c77d6f707d20))
* **issue-pr-context:** floor token estimate at chars/4 to honor budget on compressible inputs ([#2035](https://github.com/stranske/Workflows/issues/2035)) ([14712a7](https://github.com/stranske/Workflows/commit/14712a74486e8cc0325e7a818896dd75b32865ec))
* keep autofix pins out of template sync ([4a242d0](https://github.com/stranske/Workflows/commit/4a242d0dee51ed00e3a271e3441af475ffbb0597))
* keep dev tool sync pins exact ([#2438](https://github.com/stranske/Workflows/issues/2438)) ([2e6a216](https://github.com/stranske/Workflows/commit/2e6a216df056fddbea5fbb91171288137485fb4c))
* keep OpenAI embedding api key runtime-compatible ([d6671de](https://github.com/stranske/Workflows/commit/d6671de8acc0e2116ff750242503d71abeed5e5f))
* keep OpenAI embedding api key runtime-compatible ([ed2b6d1](https://github.com/stranske/Workflows/commit/ed2b6d12b00eb2ba419ca562744195e03132f44b))
* keep OpenAI embedding key typed ([dac84c9](https://github.com/stranske/Workflows/commit/dac84c9ea5fb5a3269de9ce10caa134d16f57886))
* keep packaged test helper detection ([f375fd1](https://github.com/stranske/Workflows/commit/f375fd1c92f6cb0569f4c793dd1885eb49e698f2))
* keep synced metrics script self-contained ([6456318](https://github.com/stranske/Workflows/commit/6456318693452d93e6e4be49edb4f82ba62e883a))
* keep synced metrics script self-contained ([ca668dd](https://github.com/stranske/Workflows/commit/ca668dd1d60b54742ef3a94edfa96b7ef857e648))
* keepalive no-checklist handling + state-fingerprint 401/403 fallback ([#2010](https://github.com/stranske/Workflows/issues/2010)) ([3e95db2](https://github.com/stranske/Workflows/commit/3e95db222c008dacb5eedb7f74d5c6c288bf494b))
* **keepalive:** bound completed run-cap lookback ([#2322](https://github.com/stranske/Workflows/issues/2322)) ([0af9af7](https://github.com/stranske/Workflows/commit/0af9af7babd27ce1c5e3664149f610b83f9e12f6))
* **keepalive:** honor dry-run for post-work mutations ([#2269](https://github.com/stranske/Workflows/issues/2269)) ([#2293](https://github.com/stranske/Workflows/issues/2293)) ([d82b31b](https://github.com/stranske/Workflows/commit/d82b31b2a72d33635fda5c9f456f2decd8c78dff))
* **keepalive:** normaliseConfig preserves verifier_agent / progress_review_threshold / complete_gate_failure_rounds ([#2329](https://github.com/stranske/Workflows/issues/2329)) ([72e7551](https://github.com/stranske/Workflows/commit/72e75514601b68e2e8c7105c987d31da8bc5db4c))
* **langsmith:** stop zero-signal dashboard churn ([#2273](https://github.com/stranske/Workflows/issues/2273)) ([f5fcb08](https://github.com/stranske/Workflows/commit/f5fcb088dbca9cadd5ac0292e8b1dcfc0fc10ee0))
* **maint-65:** add idempotent label docs sync tests ([#1992](https://github.com/stranske/Workflows/issues/1992)) ([d5fd721](https://github.com/stranske/Workflows/commit/d5fd721f4039f5c4222cf03167d6db358560a3cc))
* **maint-69:** open ops issue on sync failure ([#1977](https://github.com/stranske/Workflows/issues/1977)) ([256b29c](https://github.com/stranske/Workflows/commit/256b29ca07a2b8fd6f566f55097eabb674457f5b))
* **maint:** use published action versions in bootstrap workflow ([edf3125](https://github.com/stranske/Workflows/commit/edf3125455a1241f22f19042d43f2944144920f1))
* narrow workflow sync acceptance markers ([68841e0](https://github.com/stranske/Workflows/commit/68841e01bead5fe8d60e9fb4270b8865cb9def5f))
* narrow workflow sync acceptance markers ([01a009b](https://github.com/stranske/Workflows/commit/01a009b5d156fa17216d00d616909020fe69299e))
* pass OpenAI embeddings api key as SecretStr ([7761664](https://github.com/stranske/Workflows/commit/77616646727b5ff8a96e3ce74a8f19ecaff71502))
* pass OpenAI embeddings api key as SecretStr ([aa6f19a](https://github.com/stranske/Workflows/commit/aa6f19a0022e396aa2131cc4a78d77dcbfe320f6))
* pass OpenAI embeddings api key as string ([#2255](https://github.com/stranske/Workflows/issues/2255)) ([ee3ef5a](https://github.com/stranske/Workflows/commit/ee3ef5a07526baae974431e9fd40ad4a32895ed9))
* pass OpenAI embeddings api key correctly ([#2253](https://github.com/stranske/Workflows/issues/2253)) ([220e4d5](https://github.com/stranske/Workflows/commit/220e4d503270402f9ab647f40359b9ea770308d9))
* pass PR number to fingerprint persistence ([8daf535](https://github.com/stranske/Workflows/commit/8daf535b83dba502dfd0a290417f4856456bb536))
* pin reusable ci workflows checkout ref ([#2068](https://github.com/stranske/Workflows/issues/2068)) ([1495e2d](https://github.com/stranske/Workflows/commit/1495e2d71e292708d5b41da7cb6cec4f8f806ebd))
* prefer gpt-5.5 for chatgpt codex runs ([#2239](https://github.com/stranske/Workflows/issues/2239)) ([b88c06d](https://github.com/stranske/Workflows/commit/b88c06d19ecf49c441a01560aae61fe10a679b50))
* preserve label-only tracker matching ([#2120](https://github.com/stranske/Workflows/issues/2120)) ([f5e74e0](https://github.com/stranske/Workflows/commit/f5e74e0f1cdf95e8d237d12cdc63bbf53f1f6439))
* preserve metrics after partial parse errors ([44d51b7](https://github.com/stranske/Workflows/commit/44d51b72f58af2242821fae89108ea2c8d4d2d2c))
* preserve metrics after partial parse errors ([088fd4f](https://github.com/stranske/Workflows/commit/088fd4f8bd40479ac83452833a7442a4e4f30eb8))
* read pytest pythonpath configs ([#2226](https://github.com/stranske/Workflows/issues/2226)) ([1889240](https://github.com/stranske/Workflows/commit/18892408ec48b75a020f49435add3abec4be57c0))
* refine packaged test module detection ([#2225](https://github.com/stranske/Workflows/issues/2225)) ([d0a03fc](https://github.com/stranske/Workflows/commit/d0a03fccf2d7417ee2f6dd1179b0ad9cf42a39c1))
* refine test helper dependency detection ([#2222](https://github.com/stranske/Workflows/issues/2222)) ([edca117](https://github.com/stranske/Workflows/commit/edca1176fcce7cbb661e8b639c6f891863d460af))
* require coverage artifacts for coverage guard run ([#2164](https://github.com/stranske/Workflows/issues/2164)) ([c3f0074](https://github.com/stranske/Workflows/commit/c3f00747347439f9bc6f023734df6f8b7aa682c9))
* require tracker identity markers ([#2050](https://github.com/stranske/Workflows/issues/2050)) ([b68d433](https://github.com/stranske/Workflows/commit/b68d433a1f21a6bf420d98ccfad0c650606febb8))
* resolve pythonpath review debt ([#2232](https://github.com/stranske/Workflows/issues/2232)) ([b5491d8](https://github.com/stranske/Workflows/commit/b5491d83a1ef746a37e085ac8a6a80dc2ad62949))
* resolve remaining sync review debt ([6d24b9a](https://github.com/stranske/Workflows/commit/6d24b9a0fd855df3bcec9c55b9fbcd5e26fce02f))
* resolve reusable CI helper checkouts to the pinned ref ([#2346](https://github.com/stranske/Workflows/issues/2346)) ([901210f](https://github.com/stranske/Workflows/commit/901210fe0b09dec38d43c0756cc34c0dd1235330))
* resolve sync helper review debt ([610531f](https://github.com/stranske/Workflows/commit/610531f9d9f2892d22ae5b67df31d05ab3435e98))
* resolve sync helper review debt ([b683275](https://github.com/stranske/Workflows/commit/b683275a9a32a1b8253fc620f9ed3c7584532322))
* resolve sync review followup markers ([c2065bd](https://github.com/stranske/Workflows/commit/c2065bdf597d9e9c08e3cb59a15cd88db4686443))
* resolve sync tracker review debt ([e863c86](https://github.com/stranske/Workflows/commit/e863c860e6d4fffdf2863adf489ae914ad6e3306))
* resolve sync tracker review debt ([bb4d1b9](https://github.com/stranske/Workflows/commit/bb4d1b95248c758f62874494bc115639ed1c7ea8))
* resolve synced API client review debt ([#2250](https://github.com/stranske/Workflows/issues/2250)) ([47cc9bb](https://github.com/stranske/Workflows/commit/47cc9bbc8365faa6f0c7869fd64c1e69a6eda20d))
* resolve synced review debt ([#2248](https://github.com/stranske/Workflows/issues/2248)) ([28ef54c](https://github.com/stranske/Workflows/commit/28ef54ccfac96ef4899536d18eb5b76f6563b29f))
* resolve synced script type hygiene ([551f804](https://github.com/stranske/Workflows/commit/551f804fa083ed5003866b4a391ded2379d05835))
* resolve synced typecheck and gate summary failures ([c989974](https://github.com/stranske/Workflows/commit/c989974d7f676d3acbb6ccaf0e667afa6aca0184))
* resolve WORKFLOWS_STEWARD from env or module location in round2_runner ([#2331](https://github.com/stranske/Workflows/issues/2331)) ([6f80da4](https://github.com/stranske/Workflows/commit/6f80da4f87b9ff818b8fbaa86cce36dbba243058))
* retain langsmith fleet rollup artifact ([#2424](https://github.com/stranske/Workflows/issues/2424)) ([4744865](https://github.com/stranske/Workflows/commit/4744865dd6e59bcbaf6e43dd8e4ae8e9b1c136ce))
* route lock-held instructions to skip in keepalive worker gate ([#2330](https://github.com/stranske/Workflows/issues/2330)) ([af245c2](https://github.com/stranske/Workflows/commit/af245c261bf995439400564d4fccb0c4e97c9f3f))
* sanitize auto-pilot LangSmith env exports ([#2125](https://github.com/stranske/Workflows/issues/2125)) ([93a6c29](https://github.com/stranske/Workflows/commit/93a6c29c9fec486356cf5dd0a01db40177708efd))
* satisfy reusable ci scope mypy ([66e29b2](https://github.com/stranske/Workflows/commit/66e29b2a304168c228987840175c7df26ad0c45f))
* satisfy reusable ci scope mypy ([06166d9](https://github.com/stranske/Workflows/commit/06166d9c0dd483d037c66304a4c5c7abbfb97776))
* satisfy sync criterion ruff lint ([72e3bb4](https://github.com/stranske/Workflows/commit/72e3bb479439dbdbe8cd015608f74b24e07aad9e))
* satisfy sync criterion ruff lint ([ec518ad](https://github.com/stranske/Workflows/commit/ec518adbf5e29242eb50617bbd7c96fb83a1b30c))
* **security:** harden dependency bot actor checks ([#2429](https://github.com/stranske/Workflows/issues/2429)) ([5025c34](https://github.com/stranske/Workflows/commit/5025c34e7da551f266a462c6b644822d98c046e4))
* **selftest:** treat skipped zero-scenario runs as a clean pass ([#2307](https://github.com/stranske/Workflows/issues/2307)) ([a2c839a](https://github.com/stranske/Workflows/commit/a2c839aa3e3541272cb988485fe6a7c3c70d853b))
* simplify embedding provider model support ([#2252](https://github.com/stranske/Workflows/issues/2252)) ([476290c](https://github.com/stranske/Workflows/commit/476290c36aed3e2138298ba6fcb571368eeeac08))
* size round-2 subprocess timeout to full multi-turn budget ([#2334](https://github.com/stranske/Workflows/issues/2334)) ([8eb8a86](https://github.com/stranske/Workflows/commit/8eb8a86f78937299d69cc95504a1973c6f57d58f)), closes [#2326](https://github.com/stranske/Workflows/issues/2326)
* skip trip-planner vendored node modules sync ([#1969](https://github.com/stranske/Workflows/issues/1969)) ([809ee94](https://github.com/stranske/Workflows/commit/809ee94a1e15f0f65008fd6b2c838c22cb75559a))
* spawn agent in new session and use killpg to terminate process group ([#2333](https://github.com/stranske/Workflows/issues/2333)) ([6e7d3ab](https://github.com/stranske/Workflows/commit/6e7d3ab4465a0bdad12a9e46e10d4f43321fa108))
* sync gate summary helper to consumers ([#2427](https://github.com/stranske/Workflows/issues/2427)) ([dc55958](https://github.com/stranske/Workflows/commit/dc55958f8d7dd9eae35af202193df0d24be23eb0))
* sync integration dev tool pins ([#2436](https://github.com/stranske/Workflows/issues/2436)) ([f1babd5](https://github.com/stranske/Workflows/commit/f1babd519099c6705513b7b057b4fb72be45c013))
* sync reference pack helper to consumers ([d157bc1](https://github.com/stranske/Workflows/commit/d157bc1d800b30bf9b0da3d2927da1176342ed70))
* sync reference pack helper to consumers ([d2051ad](https://github.com/stranske/Workflows/commit/d2051ad8b2f401a0d313668e25d9ab3435611d26))
* **sync:** keep Template create-only workflows current ([a4968aa](https://github.com/stranske/Workflows/commit/a4968aaf2fff456b333f4874cd94e3f8b796ffa1))
* **sync:** manage docs/SETUP_CHECKLIST.md via the consumer sync manifest ([#2168](https://github.com/stranske/Workflows/issues/2168)) ([6c539be](https://github.com/stranske/Workflows/commit/6c539bea3232ae494d4d23f623a46ee5331965ad))
* **sync:** retire legacy consumer orchestrator ([#2163](https://github.com/stranske/Workflows/issues/2163)) ([08607f6](https://github.com/stranske/Workflows/commit/08607f6553ee4b376326c59385f0164b9c6f20f1))
* **templates:** add error_classifier.js to sparse-checkout in 5 consumer workflows ([#2398](https://github.com/stranske/Workflows/issues/2398)) ([07e521b](https://github.com/stranske/Workflows/commit/07e521b5044e75c746fbee37c8fc354ff083ecaf))
* **template:** unblock consumer-repo bootstrap (default_workflow_permissions, ci.yml pull_request trigger, guard allowlist) ([#2157](https://github.com/stranske/Workflows/issues/2157)) ([fe0dbbb](https://github.com/stranske/Workflows/commit/fe0dbbbbb2378c1f1cf22640d24ede4531ee84f7))
* type ci triage llm client ([#2437](https://github.com/stranske/Workflows/issues/2437)) ([7267107](https://github.com/stranske/Workflows/commit/726710701c872f70fb6d5325816e7ec862089097))
* unblock app baseline kit typecheck ([#2215](https://github.com/stranske/Workflows/issues/2215)) ([b902b42](https://github.com/stranske/Workflows/commit/b902b42fb1c8f19fcd1312115f23807508bc90f5))
* unblock dev version sync freshness reporting ([#1974](https://github.com/stranske/Workflows/issues/1974)) ([f9dbb10](https://github.com/stranske/Workflows/commit/f9dbb105cb3a639f83224500489fb7eb93155a2c))
* unblock renovate workflow updates ([#2426](https://github.com/stranske/Workflows/issues/2426)) ([dc781a8](https://github.com/stranske/Workflows/commit/dc781a85f1c12baa089f264e7fb25ea06b690857))
* unblock sync template gate failures ([#2217](https://github.com/stranske/Workflows/issues/2217)) ([6c97b27](https://github.com/stranske/Workflows/commit/6c97b27fb653923bd430cdd0f35ffdc27d00d95f))
* use canonical setup checklist maintenance link ([#2216](https://github.com/stranske/Workflows/issues/2216)) ([e2f4fde](https://github.com/stranske/Workflows/commit/e2f4fde21ac787772c8e9f4f8e551498bc543ade))
* use local eligibility action in workflows ([#2116](https://github.com/stranske/Workflows/issues/2116)) ([c5924e6](https://github.com/stranske/Workflows/commit/c5924e6ede6ca3e151e5d24dd09bd3986d9d0483))
* **verifier:** floor verdict at CONCERNS when CI failed on merge commit ([#2271](https://github.com/stranske/Workflows/issues/2271)) ([ec5fd58](https://github.com/stranske/Workflows/commit/ec5fd5862013c03c29f16e36d91bee45807f690a))
* **verifier:** include retry classifier in sparse checkouts ([c5ae1f5](https://github.com/stranske/Workflows/commit/c5ae1f5f7370504f74ee475b197117cb1824c739))
* **verifier:** pass checked PR number to reusable run ([e44246e](https://github.com/stranske/Workflows/commit/e44246ec1cdcfdccaf8c5e28ef7f42b87dce0ad4))
* **workflows:** error_classifier.js in root sparse-checkouts (+ green up the two pre-existing CI failures) ([#2402](https://github.com/stranske/Workflows/issues/2402)) ([494a262](https://github.com/stranske/Workflows/commit/494a2620485b7c18b3b77be62e329bb8504825d6))

## [1.13.0](https://github.com/stranske/Workflows/compare/v1.12.0...v1.13.0) (2026-06-18)


### Features

* **#2336:** add agent-stub garbage collector (prune_agent_stubs.py + maint-84) ([#2339](https://github.com/stranske/Workflows/issues/2339)) ([e43b361](https://github.com/stranske/Workflows/commit/e43b36147923303e27daca30d13ff2f8a0dbf8a4))
* add agent-event-eligibility composite action ([8c7c215](https://github.com/stranske/Workflows/commit/8c7c215cc2a88605684e357d7a53443dc07dcb3a))
* add artifact-cache composite action ([154d5a2](https://github.com/stranske/Workflows/commit/154d5a2e45a4d5428f4545d448a0d7a23a25e1fe))
* add deterministic docs-drift detector (scripts/check_docs_drift.py) ([#2416](https://github.com/stranske/Workflows/issues/2416)) ([c38cdd6](https://github.com/stranske/Workflows/commit/c38cdd6a0b27c60c9adf3d6ea3d2640084048d59))
* add issue-pr-context-assembly helper with token budget caps ([b0a0bc9](https://github.com/stranske/Workflows/commit/b0a0bc9eb5665d3013640157ccdd435eaf73e7bb))
* add path-classifier action ([#2000](https://github.com/stranske/Workflows/issues/2000)) ([c914b9a](https://github.com/stranske/Workflows/commit/c914b9ae05583862a9dcfad5982b4a754889852d))
* add release-please for automated releases ([#2408](https://github.com/stranske/Workflows/issues/2408)) ([4e380d1](https://github.com/stranske/Workflows/commit/4e380d18ed1825156ed6a308a5de3547f3ea47f2))
* add reusable-ci-scope helper for changed-input scenario selection ([6f8c388](https://github.com/stranske/Workflows/commit/6f8c388ef96a8275e101ac71d220dedcb10fe740))
* add Semgrep CE security scan (health-52-semgrep.yml) ([#2375](https://github.com/stranske/Workflows/issues/2375)) ([165f019](https://github.com/stranske/Workflows/commit/165f019bcc2bb4855dac00a7b39681ea3517f6c3))
* add shared runner library for prompt assembly + dispatch debounce ([#2024](https://github.com/stranske/Workflows/issues/2024)) ([cd18b3e](https://github.com/stranske/Workflows/commit/cd18b3e761d6483ec96a1d05a17b4712e5bb0ae3))
* add shared verifier config module ([#2038](https://github.com/stranske/Workflows/issues/2038)) ([7952540](https://github.com/stranske/Workflows/commit/7952540763fe342531e91b73eec1aea25eb28cde))
* add state-fingerprint shared helper for unchanged-state skip ([#1998](https://github.com/stranske/Workflows/issues/1998)) ([ac4b539](https://github.com/stranske/Workflows/commit/ac4b539c324c54ee8b53b0b57be389ee700413da))
* add sync-tracker-state shared library ([7e0c7ee](https://github.com/stranske/Workflows/commit/7e0c7eea16fe30b52124d75c86402616f747e242))
* add sync-tracker-state shared library ([89af857](https://github.com/stranske/Workflows/commit/89af8579f88c3ff7522780eb0ac85caf15d6f8d8))
* **agents:** add Cursor as a keepalive coding agent ([#2317](https://github.com/stranske/Workflows/issues/2317)) ([c505126](https://github.com/stranske/Workflows/commit/c50512601f8511951f2f8cb6549f8f33c94ec3b1))
* **agents:** add Gemini as a keepalive coding agent ([37aa314](https://github.com/stranske/Workflows/commit/37aa31432df0343c898056177c1d0be719ea4046))
* **agents:** wire agent:cursor into the autofix loop (Phase 1b) ([#2321](https://github.com/stranske/Workflows/issues/2321)) ([dbd9985](https://github.com/stranske/Workflows/commit/dbd998579752c0e06f4a429c418969c25430543e))
* **baseline-kit:** JSON/API response snapshot helper (api-snapshot modality) ([#2207](https://github.com/stranske/Workflows/issues/2207)) ([ea8ab51](https://github.com/stranske/Workflows/commit/ea8ab51fe05adb11087c29d0c669814ee50c39c9))
* **ci:** add maint-48 monthly docs-drift audit (seeds a scoped lane-actionable issue) ([#2367](https://github.com/stranske/Workflows/issues/2367)) ([d802198](https://github.com/stranske/Workflows/commit/d802198778bbfecf87904dbf1b4f079cf535959c))
* **ci:** add OpenSSF Scorecard report-only workflow ([#2376](https://github.com/stranske/Workflows/issues/2376)) ([#2377](https://github.com/stranske/Workflows/issues/2377)) ([d901069](https://github.com/stranske/Workflows/commit/d901069f322190b50a2b13540f539baadb267dc2))
* **ci:** add reusable cross-repo smoke workflow ([#2378](https://github.com/stranske/Workflows/issues/2378)) ([036af6c](https://github.com/stranske/Workflows/commit/036af6c05ac4d2f70e87bbd55c3cbaf2e8720220))
* extract auto-pilot transition logic ([#2051](https://github.com/stranske/Workflows/issues/2051)) ([a7bea98](https://github.com/stranske/Workflows/commit/a7bea98803b51d5354f6aac1111c71c5c0373ec7))
* **keepalive:** enforce pause/needs-human guardrails in the loop + level-based sweep ([#2267](https://github.com/stranske/Workflows/issues/2267)) ([#2283](https://github.com/stranske/Workflows/issues/2283)) ([b27df78](https://github.com/stranske/Workflows/commit/b27df78d2b5f28b833f1feefacd91a49d6d5ffeb))
* **maint:** automate fresh-consumer bootstrap GitHub-settings toggles ([#2170](https://github.com/stranske/Workflows/issues/2170)) ([#2171](https://github.com/stranske/Workflows/issues/2171)) ([31cd968](https://github.com/stranske/Workflows/commit/31cd968f3afaf9dc5d72de35afc59ce5b5fff36f))
* register stranske/learning-management-system as first-party consumer ([#2156](https://github.com/stranske/Workflows/issues/2156)) ([a0354c3](https://github.com/stranske/Workflows/commit/a0354c32b35a7c8650a0c5a68cd6775560a794d5))
* **repo-review:** cycle-bind blanket approvals (stale-feedback guard) ([#2272](https://github.com/stranske/Workflows/issues/2272) core) ([#2285](https://github.com/stranske/Workflows/issues/2285)) ([d2488e5](https://github.com/stranske/Workflows/commit/d2488e56fd4cb6838155c05453c6892d300f528b))
* **test:** add bot comment handler fixture coverage ([#2047](https://github.com/stranske/Workflows/issues/2047)) ([9bea92b](https://github.com/stranske/Workflows/commit/9bea92b2a0820719f459e751a448736a1e264704))
* **test:** add contract fixtures for reusable-10-ci-python inputs and artifacts ([#2055](https://github.com/stranske/Workflows/issues/2055)) ([63dc635](https://github.com/stranske/Workflows/commit/63dc635bdd6f9efdcfa44b7f790838004157119b))
* **test:** add fixture coverage for maint-50 tool-version parsing ([#2054](https://github.com/stranske/Workflows/issues/2054)) ([7364038](https://github.com/stranske/Workflows/commit/7364038c84ca597d9d0c8d068e926ba77bc651fd))
* **test:** add issue intake import fixtures ([#2053](https://github.com/stranske/Workflows/issues/2053)) ([6f96675](https://github.com/stranske/Workflows/commit/6f966752317b523305d36dbc3422353852cbef78))
* validate agent registry capacity blocks ([#2353](https://github.com/stranske/Workflows/issues/2353)) ([7d01d66](https://github.com/stranske/Workflows/commit/7d01d669128891cc3257da98e0098752b8a3dd80))
* wire agent-event-eligibility into 8 event-no-op-gate workflows ([#2003](https://github.com/stranske/Workflows/issues/2003)) ([6132c28](https://github.com/stranske/Workflows/commit/6132c28b6a9daef62e4a36f5abda716b1be67b48))
* wire artifact-cache into workflows ([#2042](https://github.com/stranske/Workflows/issues/2042)) ([ba538b0](https://github.com/stranske/Workflows/commit/ba538b0ef3c6f5a323c2fc8ff1ce633b1de25a71))
* wire issue-pr-context-assembly into 5 workflows ([#2026](https://github.com/stranske/Workflows/issues/2026)) ([fdb4c0f](https://github.com/stranske/Workflows/commit/fdb4c0f7ba1b54b7965212c3d27796a8bd640e99))
* wire path-classifier into 4 first-party CI gate workflows (Workflows-side) ([#2001](https://github.com/stranske/Workflows/issues/2001)) ([0e0674d](https://github.com/stranske/Workflows/commit/0e0674d28914e6aab3b434619a8a1d9eecdce149))
* wire reusable-ci-scope into 4 reusable-CI workflows ([#2043](https://github.com/stranske/Workflows/issues/2043)) ([c5c29ac](https://github.com/stranske/Workflows/commit/c5c29acf03a96b7f81ed5919b5d646d33f52e929))
* wire runner library into workflows ([#2027](https://github.com/stranske/Workflows/issues/2027)) ([f12a97b](https://github.com/stranske/Workflows/commit/f12a97b1bbbe684b20eb07c892100b63ce4e38b0))
* wire shared verifier config ([#2041](https://github.com/stranske/Workflows/issues/2041)) ([6bfb733](https://github.com/stranske/Workflows/commit/6bfb733d277a8132c5f1b2b98a77740c2906400e))
* wire state-fingerprint into 6 unchanged-state-skip workflows ([#2002](https://github.com/stranske/Workflows/issues/2002)) ([98f18b8](https://github.com/stranske/Workflows/commit/98f18b8cb57e94ee34ed9a00344a1e3d8a02abd2))
* wire sync-tracker-state library into sync workflows ([#2025](https://github.com/stranske/Workflows/issues/2025)) ([129cfc0](https://github.com/stranske/Workflows/commit/129cfc00ee80ee14ca0860e7fe1a573435653ebc))


### Bug Fixes

* add artifact cache consumer template ([f870067](https://github.com/stranske/Workflows/commit/f87006724d2e6f588038d315f4d3ea23bf00c16d))
* add artifact cache consumer template ([ada487e](https://github.com/stranske/Workflows/commit/ada487ed1410dc7a0fcb395186504cf08971880b))
* address Collab Admin sync review blockers ([8ac4b6f](https://github.com/stranske/Workflows/commit/8ac4b6f73d03ff7d98bd126c20e52e574c38a946))
* address consumer sync review feedback ([9c68799](https://github.com/stranske/Workflows/commit/9c687996e48384e41529dbffb25ac37d0d14f63c))
* address current sync review blockers ([d9a92a4](https://github.com/stranske/Workflows/commit/d9a92a4ff0545eff99b7bf7aada93c6cfbbfaea6))
* address current sync review blockers ([38d53d3](https://github.com/stranske/Workflows/commit/38d53d35018cab2c6352ce5910ec0d2514b45f55))
* address final sync review debt ([#2069](https://github.com/stranske/Workflows/issues/2069)) ([b944e1c](https://github.com/stranske/Workflows/commit/b944e1c6ae70e10fbc612d543957e524b09785fc))
* address refreshed sync review blockers ([#1945](https://github.com/stranske/Workflows/issues/1945)) ([f896bcb](https://github.com/stranske/Workflows/commit/f896bcbf71356eb95128062f53c1a8ccd7bae9d5))
* address replacement sync review blockers ([#2060](https://github.com/stranske/Workflows/issues/2060)) ([e09cfbb](https://github.com/stranske/Workflows/commit/e09cfbb411eabab32448e148ba491675d40e0f22))
* address replacement sync review debt ([3990dcb](https://github.com/stranske/Workflows/commit/3990dcbc47af3ddf1528d69373776744e8cf880c))
* address replacement sync review debt ([12c598a](https://github.com/stranske/Workflows/commit/12c598ad5be15b7e08da0eb44182978e8d0cf87a))
* address sync helper review debt ([50ad3bc](https://github.com/stranske/Workflows/commit/50ad3bca0d53b081e743f2603444ed2888d692e6))
* address sync helper review debt ([45e0058](https://github.com/stranske/Workflows/commit/45e00580ea8e59626e59dea71b0a41bb84959512))
* address sync review automation debt ([#2062](https://github.com/stranske/Workflows/issues/2062)) ([1339094](https://github.com/stranske/Workflows/commit/1339094087e2552adb4be8fc19391a65f6a6dc25))
* address sync review blockers ([#2058](https://github.com/stranske/Workflows/issues/2058)) ([2f3ae1d](https://github.com/stranske/Workflows/commit/2f3ae1dfdacf716ca9d39be9cc05160190765bf0))
* address sync review blockers ([#2059](https://github.com/stranske/Workflows/issues/2059)) ([8b12c11](https://github.com/stranske/Workflows/commit/8b12c11376e4c87f0f3def88c8b34c302d5c4b5a))
* address sync review feedback ([a3b2043](https://github.com/stranske/Workflows/commit/a3b2043b02fb08f2c1dc60f62ff168ea2509cf5e))
* address sync review feedback ([c8253fb](https://github.com/stranske/Workflows/commit/c8253fbc3e10f8a3a74e1b79dce7dd05b54caf80))
* address sync review feedback ([b975c90](https://github.com/stranske/Workflows/commit/b975c900bcb4fa40d9ab04ad6cf78485f7933469))
* address sync review follow-ups ([#2119](https://github.com/stranske/Workflows/issues/2119)) ([f3098b7](https://github.com/stranske/Workflows/commit/f3098b759f619007b4850f52956ef7525273f651))
* address sync review followups ([#2063](https://github.com/stranske/Workflows/issues/2063)) ([be246c1](https://github.com/stranske/Workflows/commit/be246c17ba7041107c4a0fc5c4cf6e6ccaf46505))
* address sync review helper feedback ([#2040](https://github.com/stranske/Workflows/issues/2040)) ([5f2cdce](https://github.com/stranske/Workflows/commit/5f2cdcefbc90142e95a564351f84900315915214))
* address sync review rerun blockers ([598469d](https://github.com/stranske/Workflows/commit/598469d200e8498c131c169d7d319abeaa2c4036))
* address sync review rerun blockers ([186176a](https://github.com/stranske/Workflows/commit/186176ae9398873d41e1bc1781aade98b93ccfbc))
* address sync review source blockers ([#1940](https://github.com/stranske/Workflows/issues/1940)) ([3546ba5](https://github.com/stranske/Workflows/commit/3546ba58036e097e10202e05d49ac20ca6d860d5))
* address sync review source context regressions ([#1957](https://github.com/stranske/Workflows/issues/1957)) ([aae9aaf](https://github.com/stranske/Workflows/commit/aae9aaf0f5abb9041cdf29cd628d89bc53addd73))
* address sync source review blockers ([#1941](https://github.com/stranske/Workflows/issues/1941)) ([e8b35a3](https://github.com/stranske/Workflows/commit/e8b35a3c9216220c2f00dd01de6803798c9785f8))
* align autofix tool pin ownership ([#1971](https://github.com/stranske/Workflows/issues/1971)) ([f185e71](https://github.com/stranske/Workflows/commit/f185e71e4672169088c37a5a16132587045a21ba))
* align weekly metrics review contracts ([31af196](https://github.com/stranske/Workflows/commit/31af196c0530471372ed3ce6c5740caba0bf40fb))
* allow post ci summary path execution ([a03c6ff](https://github.com/stranske/Workflows/commit/a03c6ff48a237a1725df2f34ed0a44d978e70e41))
* allow post ci summary path execution ([5e0c177](https://github.com/stranske/Workflows/commit/5e0c177293ff5e0e67f28a8a96e34b512bd2952f))
* **app-baseline-kit:** ship PEP 561 py.typed marker ([#2204](https://github.com/stranske/Workflows/issues/2204)) ([13f9488](https://github.com/stranske/Workflows/commit/13f94883220bbfb0ca69a4666fb44a49e0ae8172))
* **autofix:** remove invalid workflow_job trigger from consumer template ([#2111](https://github.com/stranske/Workflows/issues/2111)) ([9c0b8fe](https://github.com/stranske/Workflows/commit/9c0b8fe56a3ae867ab8b704675ed1c6f4e683a56))
* avoid packaged test submodule masking ([29b5a38](https://github.com/stranske/Workflows/commit/29b5a38c8206e6de9b2f054744252ef885ad61c2))
* **backplane:** conformance gate skips on missing run envelope ([a16f3c4](https://github.com/stranske/Workflows/commit/a16f3c41e0ce8d22a42711c0dbf7a757599411db))
* bound coverage guard artifact discovery ([#2166](https://github.com/stranske/Workflows/issues/2166)) ([f264f8f](https://github.com/stranske/Workflows/commit/f264f8f4d2e56d46597f6eb9d404ff8153108476))
* bump claude code review action ([#2084](https://github.com/stranske/Workflows/issues/2084)) ([3365ea9](https://github.com/stranske/Workflows/commit/3365ea99cf254fdbe7ec244041a32209cbf42dd9))
* bump claude code review action ([#2147](https://github.com/stranske/Workflows/issues/2147)) ([8748c0b](https://github.com/stranske/Workflows/commit/8748c0b2c7e5854627469cc9073bae160c596fc7))
* bump Codex CLI for gpt-5.5 runs ([e84cd3d](https://github.com/stranske/Workflows/commit/e84cd3dbfc1af85333e6956c4b1f8186f0b7dafa))
* bump shared consumer workflow actions ([#2146](https://github.com/stranske/Workflows/issues/2146)) ([42b3291](https://github.com/stranske/Workflows/commit/42b3291c7a2f2d4b42c7e86116f319ca7d758170))
* bump shared llm dependency pins ([#2149](https://github.com/stranske/Workflows/issues/2149)) ([a450c06](https://github.com/stranske/Workflows/commit/a450c067ee36f630e3c12f45f932ea1cabea9cfc))
* bump synced Claude Code action pin ([#1970](https://github.com/stranske/Workflows/issues/1970)) ([05403e0](https://github.com/stranske/Workflows/commit/05403e0d20069547296171cad4951f8a9b815c1c))
* bump workflow llm anthropic pin ([#2061](https://github.com/stranske/Workflows/issues/2061)) ([7305a59](https://github.com/stranske/Workflows/commit/7305a59b70c54dc97b06bf328e5dd5a6a807e318))
* carry forward sync review followups ([#2117](https://github.com/stranske/Workflows/issues/2117)) ([aa5fca7](https://github.com/stranske/Workflows/commit/aa5fca74c8cf97d74d6847359c580925402f1080))
* cast ci triage llm clients ([#2439](https://github.com/stranske/Workflows/issues/2439)) ([0619452](https://github.com/stranske/Workflows/commit/061945267375b07e3af048440ee9bd1802a825d1))
* centralize checklist placeholder handling ([75c8462](https://github.com/stranske/Workflows/commit/75c8462e543d885f5a398a6d2e47d0767dd61018))
* clarify embedding provider import errors ([4f80749](https://github.com/stranske/Workflows/commit/4f80749627cee044886040427f6f0b1a6a1dbd8a))
* clear stale human blockers on keepalive success ([b01968e](https://github.com/stranske/Workflows/commit/b01968e878c83c83c949e894de5c64c0b4bfb48b))
* close remaining sync review debt ([#2065](https://github.com/stranske/Workflows/issues/2065)) ([bbb552d](https://github.com/stranske/Workflows/commit/bbb552da057ae61d4473d43c4e9305cbed1aabf2))
* collect priority weekly artifacts from producers ([#1946](https://github.com/stranske/Workflows/issues/1946)) ([559c763](https://github.com/stranske/Workflows/commit/559c76326138b8e3fc9720d212747bbe2556ea3f))
* complete metrics NDJSON parser consolidation ([7d1021d](https://github.com/stranske/Workflows/commit/7d1021db9485662bc1bec8db77a43a4229f7773a))
* consolidate 4 local _read_ndjson copies to canonical ndjson_parser ([#2340](https://github.com/stranske/Workflows/issues/2340)) ([c850cbf](https://github.com/stranske/Workflows/commit/c850cbf57ac1f2fa6808cc2ba54c0fa3823523d8))
* count LangSmith trace URL coverage ([#2124](https://github.com/stranske/Workflows/issues/2124)) ([a616da4](https://github.com/stranske/Workflows/commit/a616da4b1f32ae745f1fc2e12da7c7f4cabf5960))
* **cursor:** default cursor-agent to --model auto (stop gpt-5.5 Max API burn) ([#2381](https://github.com/stranske/Workflows/issues/2381)) ([4afc44f](https://github.com/stranske/Workflows/commit/4afc44f33f046597179d66097473897bc05d732f))
* **deps:** regenerate stale requirements.lock + reconcile pytest pin ([#2404](https://github.com/stranske/Workflows/issues/2404)) ([4e5f6fa](https://github.com/stranske/Workflows/commit/4e5f6fa38b5a6dc56656b5b1079d97229b549ad8))
* detect workflow sync feedback context ([#2032](https://github.com/stranske/Workflows/issues/2032)) ([8226332](https://github.com/stranske/Workflows/commit/8226332fd9e28145d7c2440ec3a464357a3901f4))
* dispose draft keepalive PRs ([42dcbe8](https://github.com/stranske/Workflows/commit/42dcbe8341656e395a224af981a22d19feb5f50f))
* dispose draft keepalive PRs ([7b0d88b](https://github.com/stranske/Workflows/commit/7b0d88bf8097cf85faf58f62ce3fc123a6f945b3))
* **docs:** register agents-keepalive-sweep.yml in workflow inventories + EXPECTED_NAMES ([#2286](https://github.com/stranske/Workflows/issues/2286)) ([c22c889](https://github.com/stranske/Workflows/commit/c22c889a637275fb101de7bceee332b0e2490100))
* drop placeholder checklist rows ([f6cea45](https://github.com/stranske/Workflows/commit/f6cea4550208687bf62561c35d186840f09b7e82))
* enforce Health 74 template drift guard ([#2358](https://github.com/stranske/Workflows/issues/2358)) ([88d7850](https://github.com/stranske/Workflows/commit/88d785032302e8cc663cd096f5bea47a85f403b7)), closes [#2344](https://github.com/stranske/Workflows/issues/2344)
* fall back to assembled claude prompt path ([#2067](https://github.com/stranske/Workflows/issues/2067)) ([84e7196](https://github.com/stranske/Workflows/commit/84e71963921e3e703f7e07fb90e991f7a3a6b205))
* finaliseSkip writes skip-count marker comment (issue [#2325](https://github.com/stranske/Workflows/issues/2325)) ([#2332](https://github.com/stranske/Workflows/issues/2332)) ([b5a326b](https://github.com/stranske/Workflows/commit/b5a326b0516f3c3b6b3773406208f2c5698143d9))
* group runtime dependency bumps ([7c07a3a](https://github.com/stranske/Workflows/commit/7c07a3ada881a542e10d94247013975f4889a854))
* group workflow llm dependency pins ([#2083](https://github.com/stranske/Workflows/issues/2083)) ([c6f2c49](https://github.com/stranske/Workflows/commit/c6f2c49d13a000bc69b9f7015ce80566cddc083b))
* **guard:** allow Wave 0 deprecated-workflow removals through Health 45 guard ([#2007](https://github.com/stranske/Workflows/issues/2007)) ([9a87e88](https://github.com/stranske/Workflows/commit/9a87e88315550c8f246817bb77e665f6d6c9d267))
* harden issue PR context marker decoding ([fd74ac9](https://github.com/stranske/Workflows/commit/fd74ac90fc51c23d4df0b7666622c6ac2688dbcb))
* harden pytest config discovery ([#2227](https://github.com/stranske/Workflows/issues/2227)) ([2a89714](https://github.com/stranske/Workflows/commit/2a89714b84903864def14a373de040147089c63d))
* harden pytest config pythonpath detection ([#2231](https://github.com/stranske/Workflows/issues/2231)) ([60ddb56](https://github.com/stranske/Workflows/commit/60ddb5615a7f1eabce1c5a52e3d0ee6df96ce1c3))
* harden sync review context storage ([3ec58b7](https://github.com/stranske/Workflows/commit/3ec58b79c2d54b0c3c13b9ba64ddc05fb541af17))
* harden sync review source fixes ([3156439](https://github.com/stranske/Workflows/commit/3156439a64571bde3e8a9ba655fb2b00b92a0849))
* harden synced dependency tooling ([08efd8a](https://github.com/stranske/Workflows/commit/08efd8ad97f9040a2db12c9167fda66648e30693))
* harden synced metrics parser ([5646eec](https://github.com/stranske/Workflows/commit/5646eec72d8a26c1bb053d602c977153c74cfadc))
* harden synced metrics parser ([4590511](https://github.com/stranske/Workflows/commit/459051114fd11b1a930ea04d0344e69dbad7f359))
* harden synced post-ci helpers ([#2433](https://github.com/stranske/Workflows/issues/2433)) ([adcfb62](https://github.com/stranske/Workflows/commit/adcfb6297a1243e1282eefc107e86fe2c3fe8a32))
* harden synced runner helpers ([#2044](https://github.com/stranske/Workflows/issues/2044)) ([2e359bb](https://github.com/stranske/Workflows/commit/2e359bbf806cd2871d608dc10475e3b2d2d81dcb))
* harden tracker matching and eligibility checkout ([#2121](https://github.com/stranske/Workflows/issues/2121)) ([40d5594](https://github.com/stranske/Workflows/commit/40d5594478a15aaa02c86d80d17ab5a243b0a7c6))
* **health-74:** re-baseline 7 stale template-drift allowlist entries ([#2397](https://github.com/stranske/Workflows/issues/2397)) ([f6378d5](https://github.com/stranske/Workflows/commit/f6378d53a36192ee1a17c9588be7c67a5b5df18c))
* ignore test helper modules in dependency sync ([#2221](https://github.com/stranske/Workflows/issues/2221)) ([221a83f](https://github.com/stranske/Workflows/commit/221a83f7799169d25da52aff4e26b1c82b103bd4))
* include manifest path in contract load errors ([#2218](https://github.com/stranske/Workflows/issues/2218)) ([0833781](https://github.com/stranske/Workflows/commit/083378150435ce77df939ce9d3a5274029084ccf))
* infer agent from branch before falling back to default ([91fda11](https://github.com/stranske/Workflows/commit/91fda1154140ed40fc5d195fe4c1e406e5263e72))
* **integration:** sync pytest template pin ([#2432](https://github.com/stranske/Workflows/issues/2432)) ([c9890a4](https://github.com/stranske/Workflows/commit/c9890a41ccd38bb89c0bdd3bf776c77d6f707d20))
* **issue-pr-context:** floor token estimate at chars/4 to honor budget on compressible inputs ([#2035](https://github.com/stranske/Workflows/issues/2035)) ([14712a7](https://github.com/stranske/Workflows/commit/14712a74486e8cc0325e7a818896dd75b32865ec))
* keep autofix pins out of template sync ([4a242d0](https://github.com/stranske/Workflows/commit/4a242d0dee51ed00e3a271e3441af475ffbb0597))
* keep dev tool sync pins exact ([#2438](https://github.com/stranske/Workflows/issues/2438)) ([2e6a216](https://github.com/stranske/Workflows/commit/2e6a216df056fddbea5fbb91171288137485fb4c))
* keep OpenAI embedding api key runtime-compatible ([d6671de](https://github.com/stranske/Workflows/commit/d6671de8acc0e2116ff750242503d71abeed5e5f))
* keep OpenAI embedding api key runtime-compatible ([ed2b6d1](https://github.com/stranske/Workflows/commit/ed2b6d12b00eb2ba419ca562744195e03132f44b))
* keep OpenAI embedding key typed ([dac84c9](https://github.com/stranske/Workflows/commit/dac84c9ea5fb5a3269de9ce10caa134d16f57886))
* keep packaged test helper detection ([f375fd1](https://github.com/stranske/Workflows/commit/f375fd1c92f6cb0569f4c793dd1885eb49e698f2))
* keep synced metrics script self-contained ([6456318](https://github.com/stranske/Workflows/commit/6456318693452d93e6e4be49edb4f82ba62e883a))
* keep synced metrics script self-contained ([ca668dd](https://github.com/stranske/Workflows/commit/ca668dd1d60b54742ef3a94edfa96b7ef857e648))
* keepalive no-checklist handling + state-fingerprint 401/403 fallback ([#2010](https://github.com/stranske/Workflows/issues/2010)) ([3e95db2](https://github.com/stranske/Workflows/commit/3e95db222c008dacb5eedb7f74d5c6c288bf494b))
* **keepalive:** bound completed run-cap lookback ([#2322](https://github.com/stranske/Workflows/issues/2322)) ([0af9af7](https://github.com/stranske/Workflows/commit/0af9af7babd27ce1c5e3664149f610b83f9e12f6))
* **keepalive:** honor dry-run for post-work mutations ([#2269](https://github.com/stranske/Workflows/issues/2269)) ([#2293](https://github.com/stranske/Workflows/issues/2293)) ([d82b31b](https://github.com/stranske/Workflows/commit/d82b31b2a72d33635fda5c9f456f2decd8c78dff))
* **keepalive:** normaliseConfig preserves verifier_agent / progress_review_threshold / complete_gate_failure_rounds ([#2329](https://github.com/stranske/Workflows/issues/2329)) ([72e7551](https://github.com/stranske/Workflows/commit/72e75514601b68e2e8c7105c987d31da8bc5db4c))
* **langsmith:** stop zero-signal dashboard churn ([#2273](https://github.com/stranske/Workflows/issues/2273)) ([f5fcb08](https://github.com/stranske/Workflows/commit/f5fcb088dbca9cadd5ac0292e8b1dcfc0fc10ee0))
* **maint-65:** add idempotent label docs sync tests ([#1992](https://github.com/stranske/Workflows/issues/1992)) ([d5fd721](https://github.com/stranske/Workflows/commit/d5fd721f4039f5c4222cf03167d6db358560a3cc))
* **maint-69:** open ops issue on sync failure ([#1977](https://github.com/stranske/Workflows/issues/1977)) ([256b29c](https://github.com/stranske/Workflows/commit/256b29ca07a2b8fd6f566f55097eabb674457f5b))
* **maint:** use published action versions in bootstrap workflow ([edf3125](https://github.com/stranske/Workflows/commit/edf3125455a1241f22f19042d43f2944144920f1))
* narrow workflow sync acceptance markers ([68841e0](https://github.com/stranske/Workflows/commit/68841e01bead5fe8d60e9fb4270b8865cb9def5f))
* narrow workflow sync acceptance markers ([01a009b](https://github.com/stranske/Workflows/commit/01a009b5d156fa17216d00d616909020fe69299e))
* pass OpenAI embeddings api key as SecretStr ([7761664](https://github.com/stranske/Workflows/commit/77616646727b5ff8a96e3ce74a8f19ecaff71502))
* pass OpenAI embeddings api key as SecretStr ([aa6f19a](https://github.com/stranske/Workflows/commit/aa6f19a0022e396aa2131cc4a78d77dcbfe320f6))
* pass OpenAI embeddings api key as string ([#2255](https://github.com/stranske/Workflows/issues/2255)) ([ee3ef5a](https://github.com/stranske/Workflows/commit/ee3ef5a07526baae974431e9fd40ad4a32895ed9))
* pass OpenAI embeddings api key correctly ([#2253](https://github.com/stranske/Workflows/issues/2253)) ([220e4d5](https://github.com/stranske/Workflows/commit/220e4d503270402f9ab647f40359b9ea770308d9))
* pass PR number to fingerprint persistence ([8daf535](https://github.com/stranske/Workflows/commit/8daf535b83dba502dfd0a290417f4856456bb536))
* pin reusable ci workflows checkout ref ([#2068](https://github.com/stranske/Workflows/issues/2068)) ([1495e2d](https://github.com/stranske/Workflows/commit/1495e2d71e292708d5b41da7cb6cec4f8f806ebd))
* prefer gpt-5.5 for chatgpt codex runs ([#2239](https://github.com/stranske/Workflows/issues/2239)) ([b88c06d](https://github.com/stranske/Workflows/commit/b88c06d19ecf49c441a01560aae61fe10a679b50))
* preserve label-only tracker matching ([#2120](https://github.com/stranske/Workflows/issues/2120)) ([f5e74e0](https://github.com/stranske/Workflows/commit/f5e74e0f1cdf95e8d237d12cdc63bbf53f1f6439))
* preserve metrics after partial parse errors ([44d51b7](https://github.com/stranske/Workflows/commit/44d51b72f58af2242821fae89108ea2c8d4d2d2c))
* preserve metrics after partial parse errors ([088fd4f](https://github.com/stranske/Workflows/commit/088fd4f8bd40479ac83452833a7442a4e4f30eb8))
* read pytest pythonpath configs ([#2226](https://github.com/stranske/Workflows/issues/2226)) ([1889240](https://github.com/stranske/Workflows/commit/18892408ec48b75a020f49435add3abec4be57c0))
* refine packaged test module detection ([#2225](https://github.com/stranske/Workflows/issues/2225)) ([d0a03fc](https://github.com/stranske/Workflows/commit/d0a03fccf2d7417ee2f6dd1179b0ad9cf42a39c1))
* refine test helper dependency detection ([#2222](https://github.com/stranske/Workflows/issues/2222)) ([edca117](https://github.com/stranske/Workflows/commit/edca1176fcce7cbb661e8b639c6f891863d460af))
* require coverage artifacts for coverage guard run ([#2164](https://github.com/stranske/Workflows/issues/2164)) ([c3f0074](https://github.com/stranske/Workflows/commit/c3f00747347439f9bc6f023734df6f8b7aa682c9))
* require tracker identity markers ([#2050](https://github.com/stranske/Workflows/issues/2050)) ([b68d433](https://github.com/stranske/Workflows/commit/b68d433a1f21a6bf420d98ccfad0c650606febb8))
* resolve pythonpath review debt ([#2232](https://github.com/stranske/Workflows/issues/2232)) ([b5491d8](https://github.com/stranske/Workflows/commit/b5491d83a1ef746a37e085ac8a6a80dc2ad62949))
* resolve remaining sync review debt ([6d24b9a](https://github.com/stranske/Workflows/commit/6d24b9a0fd855df3bcec9c55b9fbcd5e26fce02f))
* resolve reusable CI helper checkouts to the pinned ref ([#2346](https://github.com/stranske/Workflows/issues/2346)) ([901210f](https://github.com/stranske/Workflows/commit/901210fe0b09dec38d43c0756cc34c0dd1235330))
* resolve sync helper review debt ([610531f](https://github.com/stranske/Workflows/commit/610531f9d9f2892d22ae5b67df31d05ab3435e98))
* resolve sync helper review debt ([b683275](https://github.com/stranske/Workflows/commit/b683275a9a32a1b8253fc620f9ed3c7584532322))
* resolve sync review followup markers ([c2065bd](https://github.com/stranske/Workflows/commit/c2065bdf597d9e9c08e3cb59a15cd88db4686443))
* resolve sync tracker review debt ([e863c86](https://github.com/stranske/Workflows/commit/e863c860e6d4fffdf2863adf489ae914ad6e3306))
* resolve sync tracker review debt ([bb4d1b9](https://github.com/stranske/Workflows/commit/bb4d1b95248c758f62874494bc115639ed1c7ea8))
* resolve synced API client review debt ([#2250](https://github.com/stranske/Workflows/issues/2250)) ([47cc9bb](https://github.com/stranske/Workflows/commit/47cc9bbc8365faa6f0c7869fd64c1e69a6eda20d))
* resolve synced review debt ([#2248](https://github.com/stranske/Workflows/issues/2248)) ([28ef54c](https://github.com/stranske/Workflows/commit/28ef54ccfac96ef4899536d18eb5b76f6563b29f))
* resolve synced script type hygiene ([551f804](https://github.com/stranske/Workflows/commit/551f804fa083ed5003866b4a391ded2379d05835))
* resolve synced typecheck and gate summary failures ([c989974](https://github.com/stranske/Workflows/commit/c989974d7f676d3acbb6ccaf0e667afa6aca0184))
* resolve WORKFLOWS_STEWARD from env or module location in round2_runner ([#2331](https://github.com/stranske/Workflows/issues/2331)) ([6f80da4](https://github.com/stranske/Workflows/commit/6f80da4f87b9ff818b8fbaa86cce36dbba243058))
* retain langsmith fleet rollup artifact ([#2424](https://github.com/stranske/Workflows/issues/2424)) ([4744865](https://github.com/stranske/Workflows/commit/4744865dd6e59bcbaf6e43dd8e4ae8e9b1c136ce))
* route lock-held instructions to skip in keepalive worker gate ([#2330](https://github.com/stranske/Workflows/issues/2330)) ([af245c2](https://github.com/stranske/Workflows/commit/af245c261bf995439400564d4fccb0c4e97c9f3f))
* sanitize auto-pilot LangSmith env exports ([#2125](https://github.com/stranske/Workflows/issues/2125)) ([93a6c29](https://github.com/stranske/Workflows/commit/93a6c29c9fec486356cf5dd0a01db40177708efd))
* satisfy reusable ci scope mypy ([66e29b2](https://github.com/stranske/Workflows/commit/66e29b2a304168c228987840175c7df26ad0c45f))
* satisfy reusable ci scope mypy ([06166d9](https://github.com/stranske/Workflows/commit/06166d9c0dd483d037c66304a4c5c7abbfb97776))
* satisfy sync criterion ruff lint ([72e3bb4](https://github.com/stranske/Workflows/commit/72e3bb479439dbdbe8cd015608f74b24e07aad9e))
* satisfy sync criterion ruff lint ([ec518ad](https://github.com/stranske/Workflows/commit/ec518adbf5e29242eb50617bbd7c96fb83a1b30c))
* **security:** harden dependency bot actor checks ([#2429](https://github.com/stranske/Workflows/issues/2429)) ([5025c34](https://github.com/stranske/Workflows/commit/5025c34e7da551f266a462c6b644822d98c046e4))
* **selftest:** treat skipped zero-scenario runs as a clean pass ([#2307](https://github.com/stranske/Workflows/issues/2307)) ([a2c839a](https://github.com/stranske/Workflows/commit/a2c839aa3e3541272cb988485fe6a7c3c70d853b))
* simplify embedding provider model support ([#2252](https://github.com/stranske/Workflows/issues/2252)) ([476290c](https://github.com/stranske/Workflows/commit/476290c36aed3e2138298ba6fcb571368eeeac08))
* size round-2 subprocess timeout to full multi-turn budget ([#2334](https://github.com/stranske/Workflows/issues/2334)) ([8eb8a86](https://github.com/stranske/Workflows/commit/8eb8a86f78937299d69cc95504a1973c6f57d58f)), closes [#2326](https://github.com/stranske/Workflows/issues/2326)
* skip trip-planner vendored node modules sync ([#1969](https://github.com/stranske/Workflows/issues/1969)) ([809ee94](https://github.com/stranske/Workflows/commit/809ee94a1e15f0f65008fd6b2c838c22cb75559a))
* spawn agent in new session and use killpg to terminate process group ([#2333](https://github.com/stranske/Workflows/issues/2333)) ([6e7d3ab](https://github.com/stranske/Workflows/commit/6e7d3ab4465a0bdad12a9e46e10d4f43321fa108))
* sync gate summary helper to consumers ([#2427](https://github.com/stranske/Workflows/issues/2427)) ([dc55958](https://github.com/stranske/Workflows/commit/dc55958f8d7dd9eae35af202193df0d24be23eb0))
* sync integration dev tool pins ([#2436](https://github.com/stranske/Workflows/issues/2436)) ([f1babd5](https://github.com/stranske/Workflows/commit/f1babd519099c6705513b7b057b4fb72be45c013))
* sync reference pack helper to consumers ([d157bc1](https://github.com/stranske/Workflows/commit/d157bc1d800b30bf9b0da3d2927da1176342ed70))
* sync reference pack helper to consumers ([d2051ad](https://github.com/stranske/Workflows/commit/d2051ad8b2f401a0d313668e25d9ab3435611d26))
* **sync:** keep Template create-only workflows current ([a4968aa](https://github.com/stranske/Workflows/commit/a4968aaf2fff456b333f4874cd94e3f8b796ffa1))
* **sync:** manage docs/SETUP_CHECKLIST.md via the consumer sync manifest ([#2168](https://github.com/stranske/Workflows/issues/2168)) ([6c539be](https://github.com/stranske/Workflows/commit/6c539bea3232ae494d4d23f623a46ee5331965ad))
* **sync:** retire legacy consumer orchestrator ([#2163](https://github.com/stranske/Workflows/issues/2163)) ([08607f6](https://github.com/stranske/Workflows/commit/08607f6553ee4b376326c59385f0164b9c6f20f1))
* **templates:** add error_classifier.js to sparse-checkout in 5 consumer workflows ([#2398](https://github.com/stranske/Workflows/issues/2398)) ([07e521b](https://github.com/stranske/Workflows/commit/07e521b5044e75c746fbee37c8fc354ff083ecaf))
* **template:** unblock consumer-repo bootstrap (default_workflow_permissions, ci.yml pull_request trigger, guard allowlist) ([#2157](https://github.com/stranske/Workflows/issues/2157)) ([fe0dbbb](https://github.com/stranske/Workflows/commit/fe0dbbbbb2378c1f1cf22640d24ede4531ee84f7))
* type ci triage llm client ([#2437](https://github.com/stranske/Workflows/issues/2437)) ([7267107](https://github.com/stranske/Workflows/commit/726710701c872f70fb6d5325816e7ec862089097))
* unblock app baseline kit typecheck ([#2215](https://github.com/stranske/Workflows/issues/2215)) ([b902b42](https://github.com/stranske/Workflows/commit/b902b42fb1c8f19fcd1312115f23807508bc90f5))
* unblock dev version sync freshness reporting ([#1974](https://github.com/stranske/Workflows/issues/1974)) ([f9dbb10](https://github.com/stranske/Workflows/commit/f9dbb105cb3a639f83224500489fb7eb93155a2c))
* unblock renovate workflow updates ([#2426](https://github.com/stranske/Workflows/issues/2426)) ([dc781a8](https://github.com/stranske/Workflows/commit/dc781a85f1c12baa089f264e7fb25ea06b690857))
* unblock sync template gate failures ([#2217](https://github.com/stranske/Workflows/issues/2217)) ([6c97b27](https://github.com/stranske/Workflows/commit/6c97b27fb653923bd430cdd0f35ffdc27d00d95f))
* use canonical setup checklist maintenance link ([#2216](https://github.com/stranske/Workflows/issues/2216)) ([e2f4fde](https://github.com/stranske/Workflows/commit/e2f4fde21ac787772c8e9f4f8e551498bc543ade))
* use local eligibility action in workflows ([#2116](https://github.com/stranske/Workflows/issues/2116)) ([c5924e6](https://github.com/stranske/Workflows/commit/c5924e6ede6ca3e151e5d24dd09bd3986d9d0483))
* **verifier:** floor verdict at CONCERNS when CI failed on merge commit ([#2271](https://github.com/stranske/Workflows/issues/2271)) ([ec5fd58](https://github.com/stranske/Workflows/commit/ec5fd5862013c03c29f16e36d91bee45807f690a))
* **verifier:** include retry classifier in sparse checkouts ([c5ae1f5](https://github.com/stranske/Workflows/commit/c5ae1f5f7370504f74ee475b197117cb1824c739))
* **verifier:** pass checked PR number to reusable run ([e44246e](https://github.com/stranske/Workflows/commit/e44246ec1cdcfdccaf8c5e28ef7f42b87dce0ad4))
* **workflows:** error_classifier.js in root sparse-checkouts (+ green up the two pre-existing CI failures) ([#2402](https://github.com/stranske/Workflows/issues/2402)) ([494a262](https://github.com/stranske/Workflows/commit/494a2620485b7c18b3b77be62e329bb8504825d6))

## [1.12.0](https://github.com/stranske/Workflows/compare/v1.11.0...v1.12.0) (2026-06-18)


### Features

* **#2336:** add agent-stub garbage collector (prune_agent_stubs.py + maint-84) ([#2339](https://github.com/stranske/Workflows/issues/2339)) ([e43b361](https://github.com/stranske/Workflows/commit/e43b36147923303e27daca30d13ff2f8a0dbf8a4))
* add agent-event-eligibility composite action ([8c7c215](https://github.com/stranske/Workflows/commit/8c7c215cc2a88605684e357d7a53443dc07dcb3a))
* add artifact-cache composite action ([154d5a2](https://github.com/stranske/Workflows/commit/154d5a2e45a4d5428f4545d448a0d7a23a25e1fe))
* add deterministic docs-drift detector (scripts/check_docs_drift.py) ([#2416](https://github.com/stranske/Workflows/issues/2416)) ([c38cdd6](https://github.com/stranske/Workflows/commit/c38cdd6a0b27c60c9adf3d6ea3d2640084048d59))
* add issue-pr-context-assembly helper with token budget caps ([b0a0bc9](https://github.com/stranske/Workflows/commit/b0a0bc9eb5665d3013640157ccdd435eaf73e7bb))
* add path-classifier action ([#2000](https://github.com/stranske/Workflows/issues/2000)) ([c914b9a](https://github.com/stranske/Workflows/commit/c914b9ae05583862a9dcfad5982b4a754889852d))
* add release-please for automated releases ([#2408](https://github.com/stranske/Workflows/issues/2408)) ([4e380d1](https://github.com/stranske/Workflows/commit/4e380d18ed1825156ed6a308a5de3547f3ea47f2))
* add reusable-ci-scope helper for changed-input scenario selection ([6f8c388](https://github.com/stranske/Workflows/commit/6f8c388ef96a8275e101ac71d220dedcb10fe740))
* add Semgrep CE security scan (health-52-semgrep.yml) ([#2375](https://github.com/stranske/Workflows/issues/2375)) ([165f019](https://github.com/stranske/Workflows/commit/165f019bcc2bb4855dac00a7b39681ea3517f6c3))
* add shared runner library for prompt assembly + dispatch debounce ([#2024](https://github.com/stranske/Workflows/issues/2024)) ([cd18b3e](https://github.com/stranske/Workflows/commit/cd18b3e761d6483ec96a1d05a17b4712e5bb0ae3))
* add shared verifier config module ([#2038](https://github.com/stranske/Workflows/issues/2038)) ([7952540](https://github.com/stranske/Workflows/commit/7952540763fe342531e91b73eec1aea25eb28cde))
* add state-fingerprint shared helper for unchanged-state skip ([#1998](https://github.com/stranske/Workflows/issues/1998)) ([ac4b539](https://github.com/stranske/Workflows/commit/ac4b539c324c54ee8b53b0b57be389ee700413da))
* add sync-tracker-state shared library ([7e0c7ee](https://github.com/stranske/Workflows/commit/7e0c7eea16fe30b52124d75c86402616f747e242))
* add sync-tracker-state shared library ([89af857](https://github.com/stranske/Workflows/commit/89af8579f88c3ff7522780eb0ac85caf15d6f8d8))
* **agents:** add Cursor as a keepalive coding agent ([#2317](https://github.com/stranske/Workflows/issues/2317)) ([c505126](https://github.com/stranske/Workflows/commit/c50512601f8511951f2f8cb6549f8f33c94ec3b1))
* **agents:** add Gemini as a keepalive coding agent ([37aa314](https://github.com/stranske/Workflows/commit/37aa31432df0343c898056177c1d0be719ea4046))
* **agents:** wire agent:cursor into the autofix loop (Phase 1b) ([#2321](https://github.com/stranske/Workflows/issues/2321)) ([dbd9985](https://github.com/stranske/Workflows/commit/dbd998579752c0e06f4a429c418969c25430543e))
* **baseline-kit:** JSON/API response snapshot helper (api-snapshot modality) ([#2207](https://github.com/stranske/Workflows/issues/2207)) ([ea8ab51](https://github.com/stranske/Workflows/commit/ea8ab51fe05adb11087c29d0c669814ee50c39c9))
* **ci:** add maint-48 monthly docs-drift audit (seeds a scoped lane-actionable issue) ([#2367](https://github.com/stranske/Workflows/issues/2367)) ([d802198](https://github.com/stranske/Workflows/commit/d802198778bbfecf87904dbf1b4f079cf535959c))
* **ci:** add OpenSSF Scorecard report-only workflow ([#2376](https://github.com/stranske/Workflows/issues/2376)) ([#2377](https://github.com/stranske/Workflows/issues/2377)) ([d901069](https://github.com/stranske/Workflows/commit/d901069f322190b50a2b13540f539baadb267dc2))
* **ci:** add reusable cross-repo smoke workflow ([#2378](https://github.com/stranske/Workflows/issues/2378)) ([036af6c](https://github.com/stranske/Workflows/commit/036af6c05ac4d2f70e87bbd55c3cbaf2e8720220))
* extract auto-pilot transition logic ([#2051](https://github.com/stranske/Workflows/issues/2051)) ([a7bea98](https://github.com/stranske/Workflows/commit/a7bea98803b51d5354f6aac1111c71c5c0373ec7))
* **keepalive:** enforce pause/needs-human guardrails in the loop + level-based sweep ([#2267](https://github.com/stranske/Workflows/issues/2267)) ([#2283](https://github.com/stranske/Workflows/issues/2283)) ([b27df78](https://github.com/stranske/Workflows/commit/b27df78d2b5f28b833f1feefacd91a49d6d5ffeb))
* **maint:** automate fresh-consumer bootstrap GitHub-settings toggles ([#2170](https://github.com/stranske/Workflows/issues/2170)) ([#2171](https://github.com/stranske/Workflows/issues/2171)) ([31cd968](https://github.com/stranske/Workflows/commit/31cd968f3afaf9dc5d72de35afc59ce5b5fff36f))
* register stranske/learning-management-system as first-party consumer ([#2156](https://github.com/stranske/Workflows/issues/2156)) ([a0354c3](https://github.com/stranske/Workflows/commit/a0354c32b35a7c8650a0c5a68cd6775560a794d5))
* **repo-review:** cycle-bind blanket approvals (stale-feedback guard) ([#2272](https://github.com/stranske/Workflows/issues/2272) core) ([#2285](https://github.com/stranske/Workflows/issues/2285)) ([d2488e5](https://github.com/stranske/Workflows/commit/d2488e56fd4cb6838155c05453c6892d300f528b))
* **test:** add bot comment handler fixture coverage ([#2047](https://github.com/stranske/Workflows/issues/2047)) ([9bea92b](https://github.com/stranske/Workflows/commit/9bea92b2a0820719f459e751a448736a1e264704))
* **test:** add contract fixtures for reusable-10-ci-python inputs and artifacts ([#2055](https://github.com/stranske/Workflows/issues/2055)) ([63dc635](https://github.com/stranske/Workflows/commit/63dc635bdd6f9efdcfa44b7f790838004157119b))
* **test:** add fixture coverage for maint-50 tool-version parsing ([#2054](https://github.com/stranske/Workflows/issues/2054)) ([7364038](https://github.com/stranske/Workflows/commit/7364038c84ca597d9d0c8d068e926ba77bc651fd))
* **test:** add issue intake import fixtures ([#2053](https://github.com/stranske/Workflows/issues/2053)) ([6f96675](https://github.com/stranske/Workflows/commit/6f966752317b523305d36dbc3422353852cbef78))
* validate agent registry capacity blocks ([#2353](https://github.com/stranske/Workflows/issues/2353)) ([7d01d66](https://github.com/stranske/Workflows/commit/7d01d669128891cc3257da98e0098752b8a3dd80))
* wire agent-event-eligibility into 8 event-no-op-gate workflows ([#2003](https://github.com/stranske/Workflows/issues/2003)) ([6132c28](https://github.com/stranske/Workflows/commit/6132c28b6a9daef62e4a36f5abda716b1be67b48))
* wire artifact-cache into workflows ([#2042](https://github.com/stranske/Workflows/issues/2042)) ([ba538b0](https://github.com/stranske/Workflows/commit/ba538b0ef3c6f5a323c2fc8ff1ce633b1de25a71))
* wire issue-pr-context-assembly into 5 workflows ([#2026](https://github.com/stranske/Workflows/issues/2026)) ([fdb4c0f](https://github.com/stranske/Workflows/commit/fdb4c0f7ba1b54b7965212c3d27796a8bd640e99))
* wire path-classifier into 4 first-party CI gate workflows (Workflows-side) ([#2001](https://github.com/stranske/Workflows/issues/2001)) ([0e0674d](https://github.com/stranske/Workflows/commit/0e0674d28914e6aab3b434619a8a1d9eecdce149))
* wire reusable-ci-scope into 4 reusable-CI workflows ([#2043](https://github.com/stranske/Workflows/issues/2043)) ([c5c29ac](https://github.com/stranske/Workflows/commit/c5c29acf03a96b7f81ed5919b5d646d33f52e929))
* wire runner library into workflows ([#2027](https://github.com/stranske/Workflows/issues/2027)) ([f12a97b](https://github.com/stranske/Workflows/commit/f12a97b1bbbe684b20eb07c892100b63ce4e38b0))
* wire shared verifier config ([#2041](https://github.com/stranske/Workflows/issues/2041)) ([6bfb733](https://github.com/stranske/Workflows/commit/6bfb733d277a8132c5f1b2b98a77740c2906400e))
* wire state-fingerprint into 6 unchanged-state-skip workflows ([#2002](https://github.com/stranske/Workflows/issues/2002)) ([98f18b8](https://github.com/stranske/Workflows/commit/98f18b8cb57e94ee34ed9a00344a1e3d8a02abd2))
* wire sync-tracker-state library into sync workflows ([#2025](https://github.com/stranske/Workflows/issues/2025)) ([129cfc0](https://github.com/stranske/Workflows/commit/129cfc00ee80ee14ca0860e7fe1a573435653ebc))


### Bug Fixes

* add artifact cache consumer template ([f870067](https://github.com/stranske/Workflows/commit/f87006724d2e6f588038d315f4d3ea23bf00c16d))
* add artifact cache consumer template ([ada487e](https://github.com/stranske/Workflows/commit/ada487ed1410dc7a0fcb395186504cf08971880b))
* address Collab Admin sync review blockers ([8ac4b6f](https://github.com/stranske/Workflows/commit/8ac4b6f73d03ff7d98bd126c20e52e574c38a946))
* address consumer sync review feedback ([9c68799](https://github.com/stranske/Workflows/commit/9c687996e48384e41529dbffb25ac37d0d14f63c))
* address current sync review blockers ([d9a92a4](https://github.com/stranske/Workflows/commit/d9a92a4ff0545eff99b7bf7aada93c6cfbbfaea6))
* address current sync review blockers ([38d53d3](https://github.com/stranske/Workflows/commit/38d53d35018cab2c6352ce5910ec0d2514b45f55))
* address final sync review debt ([#2069](https://github.com/stranske/Workflows/issues/2069)) ([b944e1c](https://github.com/stranske/Workflows/commit/b944e1c6ae70e10fbc612d543957e524b09785fc))
* address refreshed sync review blockers ([#1945](https://github.com/stranske/Workflows/issues/1945)) ([f896bcb](https://github.com/stranske/Workflows/commit/f896bcbf71356eb95128062f53c1a8ccd7bae9d5))
* address replacement sync review blockers ([#2060](https://github.com/stranske/Workflows/issues/2060)) ([e09cfbb](https://github.com/stranske/Workflows/commit/e09cfbb411eabab32448e148ba491675d40e0f22))
* address replacement sync review debt ([3990dcb](https://github.com/stranske/Workflows/commit/3990dcbc47af3ddf1528d69373776744e8cf880c))
* address replacement sync review debt ([12c598a](https://github.com/stranske/Workflows/commit/12c598ad5be15b7e08da0eb44182978e8d0cf87a))
* address sync helper review debt ([50ad3bc](https://github.com/stranske/Workflows/commit/50ad3bca0d53b081e743f2603444ed2888d692e6))
* address sync helper review debt ([45e0058](https://github.com/stranske/Workflows/commit/45e00580ea8e59626e59dea71b0a41bb84959512))
* address sync review automation debt ([#2062](https://github.com/stranske/Workflows/issues/2062)) ([1339094](https://github.com/stranske/Workflows/commit/1339094087e2552adb4be8fc19391a65f6a6dc25))
* address sync review blockers ([#2058](https://github.com/stranske/Workflows/issues/2058)) ([2f3ae1d](https://github.com/stranske/Workflows/commit/2f3ae1dfdacf716ca9d39be9cc05160190765bf0))
* address sync review blockers ([#2059](https://github.com/stranske/Workflows/issues/2059)) ([8b12c11](https://github.com/stranske/Workflows/commit/8b12c11376e4c87f0f3def88c8b34c302d5c4b5a))
* address sync review feedback ([a3b2043](https://github.com/stranske/Workflows/commit/a3b2043b02fb08f2c1dc60f62ff168ea2509cf5e))
* address sync review feedback ([c8253fb](https://github.com/stranske/Workflows/commit/c8253fbc3e10f8a3a74e1b79dce7dd05b54caf80))
* address sync review feedback ([b975c90](https://github.com/stranske/Workflows/commit/b975c900bcb4fa40d9ab04ad6cf78485f7933469))
* address sync review follow-ups ([#2119](https://github.com/stranske/Workflows/issues/2119)) ([f3098b7](https://github.com/stranske/Workflows/commit/f3098b759f619007b4850f52956ef7525273f651))
* address sync review followups ([#2063](https://github.com/stranske/Workflows/issues/2063)) ([be246c1](https://github.com/stranske/Workflows/commit/be246c17ba7041107c4a0fc5c4cf6e6ccaf46505))
* address sync review helper feedback ([#2040](https://github.com/stranske/Workflows/issues/2040)) ([5f2cdce](https://github.com/stranske/Workflows/commit/5f2cdcefbc90142e95a564351f84900315915214))
* address sync review rerun blockers ([598469d](https://github.com/stranske/Workflows/commit/598469d200e8498c131c169d7d319abeaa2c4036))
* address sync review rerun blockers ([186176a](https://github.com/stranske/Workflows/commit/186176ae9398873d41e1bc1781aade98b93ccfbc))
* address sync review source blockers ([#1940](https://github.com/stranske/Workflows/issues/1940)) ([3546ba5](https://github.com/stranske/Workflows/commit/3546ba58036e097e10202e05d49ac20ca6d860d5))
* address sync review source context regressions ([#1957](https://github.com/stranske/Workflows/issues/1957)) ([aae9aaf](https://github.com/stranske/Workflows/commit/aae9aaf0f5abb9041cdf29cd628d89bc53addd73))
* address sync source review blockers ([#1941](https://github.com/stranske/Workflows/issues/1941)) ([e8b35a3](https://github.com/stranske/Workflows/commit/e8b35a3c9216220c2f00dd01de6803798c9785f8))
* align autofix tool pin ownership ([#1971](https://github.com/stranske/Workflows/issues/1971)) ([f185e71](https://github.com/stranske/Workflows/commit/f185e71e4672169088c37a5a16132587045a21ba))
* align weekly metrics review contracts ([31af196](https://github.com/stranske/Workflows/commit/31af196c0530471372ed3ce6c5740caba0bf40fb))
* allow post ci summary path execution ([a03c6ff](https://github.com/stranske/Workflows/commit/a03c6ff48a237a1725df2f34ed0a44d978e70e41))
* allow post ci summary path execution ([5e0c177](https://github.com/stranske/Workflows/commit/5e0c177293ff5e0e67f28a8a96e34b512bd2952f))
* **app-baseline-kit:** ship PEP 561 py.typed marker ([#2204](https://github.com/stranske/Workflows/issues/2204)) ([13f9488](https://github.com/stranske/Workflows/commit/13f94883220bbfb0ca69a4666fb44a49e0ae8172))
* **autofix:** remove invalid workflow_job trigger from consumer template ([#2111](https://github.com/stranske/Workflows/issues/2111)) ([9c0b8fe](https://github.com/stranske/Workflows/commit/9c0b8fe56a3ae867ab8b704675ed1c6f4e683a56))
* avoid packaged test submodule masking ([29b5a38](https://github.com/stranske/Workflows/commit/29b5a38c8206e6de9b2f054744252ef885ad61c2))
* **backplane:** conformance gate skips on missing run envelope ([a16f3c4](https://github.com/stranske/Workflows/commit/a16f3c41e0ce8d22a42711c0dbf7a757599411db))
* bound coverage guard artifact discovery ([#2166](https://github.com/stranske/Workflows/issues/2166)) ([f264f8f](https://github.com/stranske/Workflows/commit/f264f8f4d2e56d46597f6eb9d404ff8153108476))
* bump claude code review action ([#2084](https://github.com/stranske/Workflows/issues/2084)) ([3365ea9](https://github.com/stranske/Workflows/commit/3365ea99cf254fdbe7ec244041a32209cbf42dd9))
* bump claude code review action ([#2147](https://github.com/stranske/Workflows/issues/2147)) ([8748c0b](https://github.com/stranske/Workflows/commit/8748c0b2c7e5854627469cc9073bae160c596fc7))
* bump Codex CLI for gpt-5.5 runs ([e84cd3d](https://github.com/stranske/Workflows/commit/e84cd3dbfc1af85333e6956c4b1f8186f0b7dafa))
* bump shared consumer workflow actions ([#2146](https://github.com/stranske/Workflows/issues/2146)) ([42b3291](https://github.com/stranske/Workflows/commit/42b3291c7a2f2d4b42c7e86116f319ca7d758170))
* bump shared llm dependency pins ([#2149](https://github.com/stranske/Workflows/issues/2149)) ([a450c06](https://github.com/stranske/Workflows/commit/a450c067ee36f630e3c12f45f932ea1cabea9cfc))
* bump synced Claude Code action pin ([#1970](https://github.com/stranske/Workflows/issues/1970)) ([05403e0](https://github.com/stranske/Workflows/commit/05403e0d20069547296171cad4951f8a9b815c1c))
* bump workflow llm anthropic pin ([#2061](https://github.com/stranske/Workflows/issues/2061)) ([7305a59](https://github.com/stranske/Workflows/commit/7305a59b70c54dc97b06bf328e5dd5a6a807e318))
* carry forward sync review followups ([#2117](https://github.com/stranske/Workflows/issues/2117)) ([aa5fca7](https://github.com/stranske/Workflows/commit/aa5fca74c8cf97d74d6847359c580925402f1080))
* cast ci triage llm clients ([#2439](https://github.com/stranske/Workflows/issues/2439)) ([0619452](https://github.com/stranske/Workflows/commit/061945267375b07e3af048440ee9bd1802a825d1))
* centralize checklist placeholder handling ([75c8462](https://github.com/stranske/Workflows/commit/75c8462e543d885f5a398a6d2e47d0767dd61018))
* clarify embedding provider import errors ([4f80749](https://github.com/stranske/Workflows/commit/4f80749627cee044886040427f6f0b1a6a1dbd8a))
* clear stale human blockers on keepalive success ([b01968e](https://github.com/stranske/Workflows/commit/b01968e878c83c83c949e894de5c64c0b4bfb48b))
* close remaining sync review debt ([#2065](https://github.com/stranske/Workflows/issues/2065)) ([bbb552d](https://github.com/stranske/Workflows/commit/bbb552da057ae61d4473d43c4e9305cbed1aabf2))
* collect priority weekly artifacts from producers ([#1946](https://github.com/stranske/Workflows/issues/1946)) ([559c763](https://github.com/stranske/Workflows/commit/559c76326138b8e3fc9720d212747bbe2556ea3f))
* complete metrics NDJSON parser consolidation ([7d1021d](https://github.com/stranske/Workflows/commit/7d1021db9485662bc1bec8db77a43a4229f7773a))
* consolidate 4 local _read_ndjson copies to canonical ndjson_parser ([#2340](https://github.com/stranske/Workflows/issues/2340)) ([c850cbf](https://github.com/stranske/Workflows/commit/c850cbf57ac1f2fa6808cc2ba54c0fa3823523d8))
* count LangSmith trace URL coverage ([#2124](https://github.com/stranske/Workflows/issues/2124)) ([a616da4](https://github.com/stranske/Workflows/commit/a616da4b1f32ae745f1fc2e12da7c7f4cabf5960))
* **cursor:** default cursor-agent to --model auto (stop gpt-5.5 Max API burn) ([#2381](https://github.com/stranske/Workflows/issues/2381)) ([4afc44f](https://github.com/stranske/Workflows/commit/4afc44f33f046597179d66097473897bc05d732f))
* **deps:** regenerate stale requirements.lock + reconcile pytest pin ([#2404](https://github.com/stranske/Workflows/issues/2404)) ([4e5f6fa](https://github.com/stranske/Workflows/commit/4e5f6fa38b5a6dc56656b5b1079d97229b549ad8))
* detect workflow sync feedback context ([#2032](https://github.com/stranske/Workflows/issues/2032)) ([8226332](https://github.com/stranske/Workflows/commit/8226332fd9e28145d7c2440ec3a464357a3901f4))
* dispose draft keepalive PRs ([42dcbe8](https://github.com/stranske/Workflows/commit/42dcbe8341656e395a224af981a22d19feb5f50f))
* dispose draft keepalive PRs ([7b0d88b](https://github.com/stranske/Workflows/commit/7b0d88bf8097cf85faf58f62ce3fc123a6f945b3))
* **docs:** register agents-keepalive-sweep.yml in workflow inventories + EXPECTED_NAMES ([#2286](https://github.com/stranske/Workflows/issues/2286)) ([c22c889](https://github.com/stranske/Workflows/commit/c22c889a637275fb101de7bceee332b0e2490100))
* drop placeholder checklist rows ([f6cea45](https://github.com/stranske/Workflows/commit/f6cea4550208687bf62561c35d186840f09b7e82))
* enforce Health 74 template drift guard ([#2358](https://github.com/stranske/Workflows/issues/2358)) ([88d7850](https://github.com/stranske/Workflows/commit/88d785032302e8cc663cd096f5bea47a85f403b7)), closes [#2344](https://github.com/stranske/Workflows/issues/2344)
* fall back to assembled claude prompt path ([#2067](https://github.com/stranske/Workflows/issues/2067)) ([84e7196](https://github.com/stranske/Workflows/commit/84e71963921e3e703f7e07fb90e991f7a3a6b205))
* finaliseSkip writes skip-count marker comment (issue [#2325](https://github.com/stranske/Workflows/issues/2325)) ([#2332](https://github.com/stranske/Workflows/issues/2332)) ([b5a326b](https://github.com/stranske/Workflows/commit/b5a326b0516f3c3b6b3773406208f2c5698143d9))
* group runtime dependency bumps ([7c07a3a](https://github.com/stranske/Workflows/commit/7c07a3ada881a542e10d94247013975f4889a854))
* group workflow llm dependency pins ([#2083](https://github.com/stranske/Workflows/issues/2083)) ([c6f2c49](https://github.com/stranske/Workflows/commit/c6f2c49d13a000bc69b9f7015ce80566cddc083b))
* **guard:** allow Wave 0 deprecated-workflow removals through Health 45 guard ([#2007](https://github.com/stranske/Workflows/issues/2007)) ([9a87e88](https://github.com/stranske/Workflows/commit/9a87e88315550c8f246817bb77e665f6d6c9d267))
* harden issue PR context marker decoding ([fd74ac9](https://github.com/stranske/Workflows/commit/fd74ac90fc51c23d4df0b7666622c6ac2688dbcb))
* harden pytest config discovery ([#2227](https://github.com/stranske/Workflows/issues/2227)) ([2a89714](https://github.com/stranske/Workflows/commit/2a89714b84903864def14a373de040147089c63d))
* harden pytest config pythonpath detection ([#2231](https://github.com/stranske/Workflows/issues/2231)) ([60ddb56](https://github.com/stranske/Workflows/commit/60ddb5615a7f1eabce1c5a52e3d0ee6df96ce1c3))
* harden sync review context storage ([3ec58b7](https://github.com/stranske/Workflows/commit/3ec58b79c2d54b0c3c13b9ba64ddc05fb541af17))
* harden sync review source fixes ([3156439](https://github.com/stranske/Workflows/commit/3156439a64571bde3e8a9ba655fb2b00b92a0849))
* harden synced dependency tooling ([08efd8a](https://github.com/stranske/Workflows/commit/08efd8ad97f9040a2db12c9167fda66648e30693))
* harden synced metrics parser ([5646eec](https://github.com/stranske/Workflows/commit/5646eec72d8a26c1bb053d602c977153c74cfadc))
* harden synced metrics parser ([4590511](https://github.com/stranske/Workflows/commit/459051114fd11b1a930ea04d0344e69dbad7f359))
* harden synced post-ci helpers ([#2433](https://github.com/stranske/Workflows/issues/2433)) ([adcfb62](https://github.com/stranske/Workflows/commit/adcfb6297a1243e1282eefc107e86fe2c3fe8a32))
* harden synced runner helpers ([#2044](https://github.com/stranske/Workflows/issues/2044)) ([2e359bb](https://github.com/stranske/Workflows/commit/2e359bbf806cd2871d608dc10475e3b2d2d81dcb))
* harden tracker matching and eligibility checkout ([#2121](https://github.com/stranske/Workflows/issues/2121)) ([40d5594](https://github.com/stranske/Workflows/commit/40d5594478a15aaa02c86d80d17ab5a243b0a7c6))
* **health-74:** re-baseline 7 stale template-drift allowlist entries ([#2397](https://github.com/stranske/Workflows/issues/2397)) ([f6378d5](https://github.com/stranske/Workflows/commit/f6378d53a36192ee1a17c9588be7c67a5b5df18c))
* ignore test helper modules in dependency sync ([#2221](https://github.com/stranske/Workflows/issues/2221)) ([221a83f](https://github.com/stranske/Workflows/commit/221a83f7799169d25da52aff4e26b1c82b103bd4))
* include manifest path in contract load errors ([#2218](https://github.com/stranske/Workflows/issues/2218)) ([0833781](https://github.com/stranske/Workflows/commit/083378150435ce77df939ce9d3a5274029084ccf))
* infer agent from branch before falling back to default ([91fda11](https://github.com/stranske/Workflows/commit/91fda1154140ed40fc5d195fe4c1e406e5263e72))
* **integration:** sync pytest template pin ([#2432](https://github.com/stranske/Workflows/issues/2432)) ([c9890a4](https://github.com/stranske/Workflows/commit/c9890a41ccd38bb89c0bdd3bf776c77d6f707d20))
* **issue-pr-context:** floor token estimate at chars/4 to honor budget on compressible inputs ([#2035](https://github.com/stranske/Workflows/issues/2035)) ([14712a7](https://github.com/stranske/Workflows/commit/14712a74486e8cc0325e7a818896dd75b32865ec))
* keep autofix pins out of template sync ([4a242d0](https://github.com/stranske/Workflows/commit/4a242d0dee51ed00e3a271e3441af475ffbb0597))
* keep dev tool sync pins exact ([#2438](https://github.com/stranske/Workflows/issues/2438)) ([2e6a216](https://github.com/stranske/Workflows/commit/2e6a216df056fddbea5fbb91171288137485fb4c))
* keep OpenAI embedding api key runtime-compatible ([d6671de](https://github.com/stranske/Workflows/commit/d6671de8acc0e2116ff750242503d71abeed5e5f))
* keep OpenAI embedding api key runtime-compatible ([ed2b6d1](https://github.com/stranske/Workflows/commit/ed2b6d12b00eb2ba419ca562744195e03132f44b))
* keep OpenAI embedding key typed ([dac84c9](https://github.com/stranske/Workflows/commit/dac84c9ea5fb5a3269de9ce10caa134d16f57886))
* keep packaged test helper detection ([f375fd1](https://github.com/stranske/Workflows/commit/f375fd1c92f6cb0569f4c793dd1885eb49e698f2))
* keep synced metrics script self-contained ([6456318](https://github.com/stranske/Workflows/commit/6456318693452d93e6e4be49edb4f82ba62e883a))
* keep synced metrics script self-contained ([ca668dd](https://github.com/stranske/Workflows/commit/ca668dd1d60b54742ef3a94edfa96b7ef857e648))
* keepalive no-checklist handling + state-fingerprint 401/403 fallback ([#2010](https://github.com/stranske/Workflows/issues/2010)) ([3e95db2](https://github.com/stranske/Workflows/commit/3e95db222c008dacb5eedb7f74d5c6c288bf494b))
* **keepalive:** bound completed run-cap lookback ([#2322](https://github.com/stranske/Workflows/issues/2322)) ([0af9af7](https://github.com/stranske/Workflows/commit/0af9af7babd27ce1c5e3664149f610b83f9e12f6))
* **keepalive:** honor dry-run for post-work mutations ([#2269](https://github.com/stranske/Workflows/issues/2269)) ([#2293](https://github.com/stranske/Workflows/issues/2293)) ([d82b31b](https://github.com/stranske/Workflows/commit/d82b31b2a72d33635fda5c9f456f2decd8c78dff))
* **keepalive:** normaliseConfig preserves verifier_agent / progress_review_threshold / complete_gate_failure_rounds ([#2329](https://github.com/stranske/Workflows/issues/2329)) ([72e7551](https://github.com/stranske/Workflows/commit/72e75514601b68e2e8c7105c987d31da8bc5db4c))
* **langsmith:** stop zero-signal dashboard churn ([#2273](https://github.com/stranske/Workflows/issues/2273)) ([f5fcb08](https://github.com/stranske/Workflows/commit/f5fcb088dbca9cadd5ac0292e8b1dcfc0fc10ee0))
* **maint-65:** add idempotent label docs sync tests ([#1992](https://github.com/stranske/Workflows/issues/1992)) ([d5fd721](https://github.com/stranske/Workflows/commit/d5fd721f4039f5c4222cf03167d6db358560a3cc))
* **maint-69:** open ops issue on sync failure ([#1977](https://github.com/stranske/Workflows/issues/1977)) ([256b29c](https://github.com/stranske/Workflows/commit/256b29ca07a2b8fd6f566f55097eabb674457f5b))
* **maint:** use published action versions in bootstrap workflow ([edf3125](https://github.com/stranske/Workflows/commit/edf3125455a1241f22f19042d43f2944144920f1))
* narrow workflow sync acceptance markers ([68841e0](https://github.com/stranske/Workflows/commit/68841e01bead5fe8d60e9fb4270b8865cb9def5f))
* narrow workflow sync acceptance markers ([01a009b](https://github.com/stranske/Workflows/commit/01a009b5d156fa17216d00d616909020fe69299e))
* pass OpenAI embeddings api key as SecretStr ([7761664](https://github.com/stranske/Workflows/commit/77616646727b5ff8a96e3ce74a8f19ecaff71502))
* pass OpenAI embeddings api key as SecretStr ([aa6f19a](https://github.com/stranske/Workflows/commit/aa6f19a0022e396aa2131cc4a78d77dcbfe320f6))
* pass OpenAI embeddings api key as string ([#2255](https://github.com/stranske/Workflows/issues/2255)) ([ee3ef5a](https://github.com/stranske/Workflows/commit/ee3ef5a07526baae974431e9fd40ad4a32895ed9))
* pass OpenAI embeddings api key correctly ([#2253](https://github.com/stranske/Workflows/issues/2253)) ([220e4d5](https://github.com/stranske/Workflows/commit/220e4d503270402f9ab647f40359b9ea770308d9))
* pass PR number to fingerprint persistence ([8daf535](https://github.com/stranske/Workflows/commit/8daf535b83dba502dfd0a290417f4856456bb536))
* pin reusable ci workflows checkout ref ([#2068](https://github.com/stranske/Workflows/issues/2068)) ([1495e2d](https://github.com/stranske/Workflows/commit/1495e2d71e292708d5b41da7cb6cec4f8f806ebd))
* prefer gpt-5.5 for chatgpt codex runs ([#2239](https://github.com/stranske/Workflows/issues/2239)) ([b88c06d](https://github.com/stranske/Workflows/commit/b88c06d19ecf49c441a01560aae61fe10a679b50))
* preserve label-only tracker matching ([#2120](https://github.com/stranske/Workflows/issues/2120)) ([f5e74e0](https://github.com/stranske/Workflows/commit/f5e74e0f1cdf95e8d237d12cdc63bbf53f1f6439))
* preserve metrics after partial parse errors ([44d51b7](https://github.com/stranske/Workflows/commit/44d51b72f58af2242821fae89108ea2c8d4d2d2c))
* preserve metrics after partial parse errors ([088fd4f](https://github.com/stranske/Workflows/commit/088fd4f8bd40479ac83452833a7442a4e4f30eb8))
* read pytest pythonpath configs ([#2226](https://github.com/stranske/Workflows/issues/2226)) ([1889240](https://github.com/stranske/Workflows/commit/18892408ec48b75a020f49435add3abec4be57c0))
* refine packaged test module detection ([#2225](https://github.com/stranske/Workflows/issues/2225)) ([d0a03fc](https://github.com/stranske/Workflows/commit/d0a03fccf2d7417ee2f6dd1179b0ad9cf42a39c1))
* refine test helper dependency detection ([#2222](https://github.com/stranske/Workflows/issues/2222)) ([edca117](https://github.com/stranske/Workflows/commit/edca1176fcce7cbb661e8b639c6f891863d460af))
* require coverage artifacts for coverage guard run ([#2164](https://github.com/stranske/Workflows/issues/2164)) ([c3f0074](https://github.com/stranske/Workflows/commit/c3f00747347439f9bc6f023734df6f8b7aa682c9))
* require tracker identity markers ([#2050](https://github.com/stranske/Workflows/issues/2050)) ([b68d433](https://github.com/stranske/Workflows/commit/b68d433a1f21a6bf420d98ccfad0c650606febb8))
* resolve pythonpath review debt ([#2232](https://github.com/stranske/Workflows/issues/2232)) ([b5491d8](https://github.com/stranske/Workflows/commit/b5491d83a1ef746a37e085ac8a6a80dc2ad62949))
* resolve remaining sync review debt ([6d24b9a](https://github.com/stranske/Workflows/commit/6d24b9a0fd855df3bcec9c55b9fbcd5e26fce02f))
* resolve reusable CI helper checkouts to the pinned ref ([#2346](https://github.com/stranske/Workflows/issues/2346)) ([901210f](https://github.com/stranske/Workflows/commit/901210fe0b09dec38d43c0756cc34c0dd1235330))
* resolve sync helper review debt ([610531f](https://github.com/stranske/Workflows/commit/610531f9d9f2892d22ae5b67df31d05ab3435e98))
* resolve sync helper review debt ([b683275](https://github.com/stranske/Workflows/commit/b683275a9a32a1b8253fc620f9ed3c7584532322))
* resolve sync review followup markers ([c2065bd](https://github.com/stranske/Workflows/commit/c2065bdf597d9e9c08e3cb59a15cd88db4686443))
* resolve sync tracker review debt ([e863c86](https://github.com/stranske/Workflows/commit/e863c860e6d4fffdf2863adf489ae914ad6e3306))
* resolve sync tracker review debt ([bb4d1b9](https://github.com/stranske/Workflows/commit/bb4d1b95248c758f62874494bc115639ed1c7ea8))
* resolve synced API client review debt ([#2250](https://github.com/stranske/Workflows/issues/2250)) ([47cc9bb](https://github.com/stranske/Workflows/commit/47cc9bbc8365faa6f0c7869fd64c1e69a6eda20d))
* resolve synced review debt ([#2248](https://github.com/stranske/Workflows/issues/2248)) ([28ef54c](https://github.com/stranske/Workflows/commit/28ef54ccfac96ef4899536d18eb5b76f6563b29f))
* resolve synced script type hygiene ([551f804](https://github.com/stranske/Workflows/commit/551f804fa083ed5003866b4a391ded2379d05835))
* resolve synced typecheck and gate summary failures ([c989974](https://github.com/stranske/Workflows/commit/c989974d7f676d3acbb6ccaf0e667afa6aca0184))
* resolve WORKFLOWS_STEWARD from env or module location in round2_runner ([#2331](https://github.com/stranske/Workflows/issues/2331)) ([6f80da4](https://github.com/stranske/Workflows/commit/6f80da4f87b9ff818b8fbaa86cce36dbba243058))
* retain langsmith fleet rollup artifact ([#2424](https://github.com/stranske/Workflows/issues/2424)) ([4744865](https://github.com/stranske/Workflows/commit/4744865dd6e59bcbaf6e43dd8e4ae8e9b1c136ce))
* route lock-held instructions to skip in keepalive worker gate ([#2330](https://github.com/stranske/Workflows/issues/2330)) ([af245c2](https://github.com/stranske/Workflows/commit/af245c261bf995439400564d4fccb0c4e97c9f3f))
* sanitize auto-pilot LangSmith env exports ([#2125](https://github.com/stranske/Workflows/issues/2125)) ([93a6c29](https://github.com/stranske/Workflows/commit/93a6c29c9fec486356cf5dd0a01db40177708efd))
* satisfy reusable ci scope mypy ([66e29b2](https://github.com/stranske/Workflows/commit/66e29b2a304168c228987840175c7df26ad0c45f))
* satisfy reusable ci scope mypy ([06166d9](https://github.com/stranske/Workflows/commit/06166d9c0dd483d037c66304a4c5c7abbfb97776))
* satisfy sync criterion ruff lint ([72e3bb4](https://github.com/stranske/Workflows/commit/72e3bb479439dbdbe8cd015608f74b24e07aad9e))
* satisfy sync criterion ruff lint ([ec518ad](https://github.com/stranske/Workflows/commit/ec518adbf5e29242eb50617bbd7c96fb83a1b30c))
* **security:** harden dependency bot actor checks ([#2429](https://github.com/stranske/Workflows/issues/2429)) ([5025c34](https://github.com/stranske/Workflows/commit/5025c34e7da551f266a462c6b644822d98c046e4))
* **selftest:** treat skipped zero-scenario runs as a clean pass ([#2307](https://github.com/stranske/Workflows/issues/2307)) ([a2c839a](https://github.com/stranske/Workflows/commit/a2c839aa3e3541272cb988485fe6a7c3c70d853b))
* simplify embedding provider model support ([#2252](https://github.com/stranske/Workflows/issues/2252)) ([476290c](https://github.com/stranske/Workflows/commit/476290c36aed3e2138298ba6fcb571368eeeac08))
* size round-2 subprocess timeout to full multi-turn budget ([#2334](https://github.com/stranske/Workflows/issues/2334)) ([8eb8a86](https://github.com/stranske/Workflows/commit/8eb8a86f78937299d69cc95504a1973c6f57d58f)), closes [#2326](https://github.com/stranske/Workflows/issues/2326)
* skip trip-planner vendored node modules sync ([#1969](https://github.com/stranske/Workflows/issues/1969)) ([809ee94](https://github.com/stranske/Workflows/commit/809ee94a1e15f0f65008fd6b2c838c22cb75559a))
* spawn agent in new session and use killpg to terminate process group ([#2333](https://github.com/stranske/Workflows/issues/2333)) ([6e7d3ab](https://github.com/stranske/Workflows/commit/6e7d3ab4465a0bdad12a9e46e10d4f43321fa108))
* sync gate summary helper to consumers ([#2427](https://github.com/stranske/Workflows/issues/2427)) ([dc55958](https://github.com/stranske/Workflows/commit/dc55958f8d7dd9eae35af202193df0d24be23eb0))
* sync integration dev tool pins ([#2436](https://github.com/stranske/Workflows/issues/2436)) ([f1babd5](https://github.com/stranske/Workflows/commit/f1babd519099c6705513b7b057b4fb72be45c013))
* sync reference pack helper to consumers ([d157bc1](https://github.com/stranske/Workflows/commit/d157bc1d800b30bf9b0da3d2927da1176342ed70))
* sync reference pack helper to consumers ([d2051ad](https://github.com/stranske/Workflows/commit/d2051ad8b2f401a0d313668e25d9ab3435611d26))
* **sync:** keep Template create-only workflows current ([a4968aa](https://github.com/stranske/Workflows/commit/a4968aaf2fff456b333f4874cd94e3f8b796ffa1))
* **sync:** manage docs/SETUP_CHECKLIST.md via the consumer sync manifest ([#2168](https://github.com/stranske/Workflows/issues/2168)) ([6c539be](https://github.com/stranske/Workflows/commit/6c539bea3232ae494d4d23f623a46ee5331965ad))
* **sync:** retire legacy consumer orchestrator ([#2163](https://github.com/stranske/Workflows/issues/2163)) ([08607f6](https://github.com/stranske/Workflows/commit/08607f6553ee4b376326c59385f0164b9c6f20f1))
* **templates:** add error_classifier.js to sparse-checkout in 5 consumer workflows ([#2398](https://github.com/stranske/Workflows/issues/2398)) ([07e521b](https://github.com/stranske/Workflows/commit/07e521b5044e75c746fbee37c8fc354ff083ecaf))
* **template:** unblock consumer-repo bootstrap (default_workflow_permissions, ci.yml pull_request trigger, guard allowlist) ([#2157](https://github.com/stranske/Workflows/issues/2157)) ([fe0dbbb](https://github.com/stranske/Workflows/commit/fe0dbbbbb2378c1f1cf22640d24ede4531ee84f7))
* type ci triage llm client ([#2437](https://github.com/stranske/Workflows/issues/2437)) ([7267107](https://github.com/stranske/Workflows/commit/726710701c872f70fb6d5325816e7ec862089097))
* unblock app baseline kit typecheck ([#2215](https://github.com/stranske/Workflows/issues/2215)) ([b902b42](https://github.com/stranske/Workflows/commit/b902b42fb1c8f19fcd1312115f23807508bc90f5))
* unblock dev version sync freshness reporting ([#1974](https://github.com/stranske/Workflows/issues/1974)) ([f9dbb10](https://github.com/stranske/Workflows/commit/f9dbb105cb3a639f83224500489fb7eb93155a2c))
* unblock renovate workflow updates ([#2426](https://github.com/stranske/Workflows/issues/2426)) ([dc781a8](https://github.com/stranske/Workflows/commit/dc781a85f1c12baa089f264e7fb25ea06b690857))
* unblock sync template gate failures ([#2217](https://github.com/stranske/Workflows/issues/2217)) ([6c97b27](https://github.com/stranske/Workflows/commit/6c97b27fb653923bd430cdd0f35ffdc27d00d95f))
* use canonical setup checklist maintenance link ([#2216](https://github.com/stranske/Workflows/issues/2216)) ([e2f4fde](https://github.com/stranske/Workflows/commit/e2f4fde21ac787772c8e9f4f8e551498bc543ade))
* use local eligibility action in workflows ([#2116](https://github.com/stranske/Workflows/issues/2116)) ([c5924e6](https://github.com/stranske/Workflows/commit/c5924e6ede6ca3e151e5d24dd09bd3986d9d0483))
* **verifier:** floor verdict at CONCERNS when CI failed on merge commit ([#2271](https://github.com/stranske/Workflows/issues/2271)) ([ec5fd58](https://github.com/stranske/Workflows/commit/ec5fd5862013c03c29f16e36d91bee45807f690a))
* **verifier:** include retry classifier in sparse checkouts ([c5ae1f5](https://github.com/stranske/Workflows/commit/c5ae1f5f7370504f74ee475b197117cb1824c739))
* **verifier:** pass checked PR number to reusable run ([e44246e](https://github.com/stranske/Workflows/commit/e44246ec1cdcfdccaf8c5e28ef7f42b87dce0ad4))
* **workflows:** error_classifier.js in root sparse-checkouts (+ green up the two pre-existing CI failures) ([#2402](https://github.com/stranske/Workflows/issues/2402)) ([494a262](https://github.com/stranske/Workflows/commit/494a2620485b7c18b3b77be62e329bb8504825d6))

## [1.11.0](https://github.com/stranske/Workflows/compare/v1.10.0...v1.11.0) (2026-06-18)


### Features

* **#2336:** add agent-stub garbage collector (prune_agent_stubs.py + maint-84) ([#2339](https://github.com/stranske/Workflows/issues/2339)) ([e43b361](https://github.com/stranske/Workflows/commit/e43b36147923303e27daca30d13ff2f8a0dbf8a4))
* add agent-event-eligibility composite action ([8c7c215](https://github.com/stranske/Workflows/commit/8c7c215cc2a88605684e357d7a53443dc07dcb3a))
* add artifact-cache composite action ([154d5a2](https://github.com/stranske/Workflows/commit/154d5a2e45a4d5428f4545d448a0d7a23a25e1fe))
* add deterministic docs-drift detector (scripts/check_docs_drift.py) ([#2416](https://github.com/stranske/Workflows/issues/2416)) ([c38cdd6](https://github.com/stranske/Workflows/commit/c38cdd6a0b27c60c9adf3d6ea3d2640084048d59))
* add issue-pr-context-assembly helper with token budget caps ([b0a0bc9](https://github.com/stranske/Workflows/commit/b0a0bc9eb5665d3013640157ccdd435eaf73e7bb))
* add path-classifier action ([#2000](https://github.com/stranske/Workflows/issues/2000)) ([c914b9a](https://github.com/stranske/Workflows/commit/c914b9ae05583862a9dcfad5982b4a754889852d))
* add release-please for automated releases ([#2408](https://github.com/stranske/Workflows/issues/2408)) ([4e380d1](https://github.com/stranske/Workflows/commit/4e380d18ed1825156ed6a308a5de3547f3ea47f2))
* add reusable-ci-scope helper for changed-input scenario selection ([6f8c388](https://github.com/stranske/Workflows/commit/6f8c388ef96a8275e101ac71d220dedcb10fe740))
* add Semgrep CE security scan (health-52-semgrep.yml) ([#2375](https://github.com/stranske/Workflows/issues/2375)) ([165f019](https://github.com/stranske/Workflows/commit/165f019bcc2bb4855dac00a7b39681ea3517f6c3))
* add shared runner library for prompt assembly + dispatch debounce ([#2024](https://github.com/stranske/Workflows/issues/2024)) ([cd18b3e](https://github.com/stranske/Workflows/commit/cd18b3e761d6483ec96a1d05a17b4712e5bb0ae3))
* add shared verifier config module ([#2038](https://github.com/stranske/Workflows/issues/2038)) ([7952540](https://github.com/stranske/Workflows/commit/7952540763fe342531e91b73eec1aea25eb28cde))
* add state-fingerprint shared helper for unchanged-state skip ([#1998](https://github.com/stranske/Workflows/issues/1998)) ([ac4b539](https://github.com/stranske/Workflows/commit/ac4b539c324c54ee8b53b0b57be389ee700413da))
* add sync-tracker-state shared library ([7e0c7ee](https://github.com/stranske/Workflows/commit/7e0c7eea16fe30b52124d75c86402616f747e242))
* add sync-tracker-state shared library ([89af857](https://github.com/stranske/Workflows/commit/89af8579f88c3ff7522780eb0ac85caf15d6f8d8))
* **agents:** add Cursor as a keepalive coding agent ([#2317](https://github.com/stranske/Workflows/issues/2317)) ([c505126](https://github.com/stranske/Workflows/commit/c50512601f8511951f2f8cb6549f8f33c94ec3b1))
* **agents:** add Gemini as a keepalive coding agent ([37aa314](https://github.com/stranske/Workflows/commit/37aa31432df0343c898056177c1d0be719ea4046))
* **agents:** wire agent:cursor into the autofix loop (Phase 1b) ([#2321](https://github.com/stranske/Workflows/issues/2321)) ([dbd9985](https://github.com/stranske/Workflows/commit/dbd998579752c0e06f4a429c418969c25430543e))
* **baseline-kit:** JSON/API response snapshot helper (api-snapshot modality) ([#2207](https://github.com/stranske/Workflows/issues/2207)) ([ea8ab51](https://github.com/stranske/Workflows/commit/ea8ab51fe05adb11087c29d0c669814ee50c39c9))
* **ci:** add maint-48 monthly docs-drift audit (seeds a scoped lane-actionable issue) ([#2367](https://github.com/stranske/Workflows/issues/2367)) ([d802198](https://github.com/stranske/Workflows/commit/d802198778bbfecf87904dbf1b4f079cf535959c))
* **ci:** add OpenSSF Scorecard report-only workflow ([#2376](https://github.com/stranske/Workflows/issues/2376)) ([#2377](https://github.com/stranske/Workflows/issues/2377)) ([d901069](https://github.com/stranske/Workflows/commit/d901069f322190b50a2b13540f539baadb267dc2))
* **ci:** add reusable cross-repo smoke workflow ([#2378](https://github.com/stranske/Workflows/issues/2378)) ([036af6c](https://github.com/stranske/Workflows/commit/036af6c05ac4d2f70e87bbd55c3cbaf2e8720220))
* extract auto-pilot transition logic ([#2051](https://github.com/stranske/Workflows/issues/2051)) ([a7bea98](https://github.com/stranske/Workflows/commit/a7bea98803b51d5354f6aac1111c71c5c0373ec7))
* **keepalive:** enforce pause/needs-human guardrails in the loop + level-based sweep ([#2267](https://github.com/stranske/Workflows/issues/2267)) ([#2283](https://github.com/stranske/Workflows/issues/2283)) ([b27df78](https://github.com/stranske/Workflows/commit/b27df78d2b5f28b833f1feefacd91a49d6d5ffeb))
* **maint:** automate fresh-consumer bootstrap GitHub-settings toggles ([#2170](https://github.com/stranske/Workflows/issues/2170)) ([#2171](https://github.com/stranske/Workflows/issues/2171)) ([31cd968](https://github.com/stranske/Workflows/commit/31cd968f3afaf9dc5d72de35afc59ce5b5fff36f))
* register stranske/learning-management-system as first-party consumer ([#2156](https://github.com/stranske/Workflows/issues/2156)) ([a0354c3](https://github.com/stranske/Workflows/commit/a0354c32b35a7c8650a0c5a68cd6775560a794d5))
* **repo-review:** cycle-bind blanket approvals (stale-feedback guard) ([#2272](https://github.com/stranske/Workflows/issues/2272) core) ([#2285](https://github.com/stranske/Workflows/issues/2285)) ([d2488e5](https://github.com/stranske/Workflows/commit/d2488e56fd4cb6838155c05453c6892d300f528b))
* **test:** add bot comment handler fixture coverage ([#2047](https://github.com/stranske/Workflows/issues/2047)) ([9bea92b](https://github.com/stranske/Workflows/commit/9bea92b2a0820719f459e751a448736a1e264704))
* **test:** add contract fixtures for reusable-10-ci-python inputs and artifacts ([#2055](https://github.com/stranske/Workflows/issues/2055)) ([63dc635](https://github.com/stranske/Workflows/commit/63dc635bdd6f9efdcfa44b7f790838004157119b))
* **test:** add fixture coverage for maint-50 tool-version parsing ([#2054](https://github.com/stranske/Workflows/issues/2054)) ([7364038](https://github.com/stranske/Workflows/commit/7364038c84ca597d9d0c8d068e926ba77bc651fd))
* **test:** add issue intake import fixtures ([#2053](https://github.com/stranske/Workflows/issues/2053)) ([6f96675](https://github.com/stranske/Workflows/commit/6f966752317b523305d36dbc3422353852cbef78))
* validate agent registry capacity blocks ([#2353](https://github.com/stranske/Workflows/issues/2353)) ([7d01d66](https://github.com/stranske/Workflows/commit/7d01d669128891cc3257da98e0098752b8a3dd80))
* wire agent-event-eligibility into 8 event-no-op-gate workflows ([#2003](https://github.com/stranske/Workflows/issues/2003)) ([6132c28](https://github.com/stranske/Workflows/commit/6132c28b6a9daef62e4a36f5abda716b1be67b48))
* wire artifact-cache into workflows ([#2042](https://github.com/stranske/Workflows/issues/2042)) ([ba538b0](https://github.com/stranske/Workflows/commit/ba538b0ef3c6f5a323c2fc8ff1ce633b1de25a71))
* wire issue-pr-context-assembly into 5 workflows ([#2026](https://github.com/stranske/Workflows/issues/2026)) ([fdb4c0f](https://github.com/stranske/Workflows/commit/fdb4c0f7ba1b54b7965212c3d27796a8bd640e99))
* wire path-classifier into 4 first-party CI gate workflows (Workflows-side) ([#2001](https://github.com/stranske/Workflows/issues/2001)) ([0e0674d](https://github.com/stranske/Workflows/commit/0e0674d28914e6aab3b434619a8a1d9eecdce149))
* wire reusable-ci-scope into 4 reusable-CI workflows ([#2043](https://github.com/stranske/Workflows/issues/2043)) ([c5c29ac](https://github.com/stranske/Workflows/commit/c5c29acf03a96b7f81ed5919b5d646d33f52e929))
* wire runner library into workflows ([#2027](https://github.com/stranske/Workflows/issues/2027)) ([f12a97b](https://github.com/stranske/Workflows/commit/f12a97b1bbbe684b20eb07c892100b63ce4e38b0))
* wire shared verifier config ([#2041](https://github.com/stranske/Workflows/issues/2041)) ([6bfb733](https://github.com/stranske/Workflows/commit/6bfb733d277a8132c5f1b2b98a77740c2906400e))
* wire state-fingerprint into 6 unchanged-state-skip workflows ([#2002](https://github.com/stranske/Workflows/issues/2002)) ([98f18b8](https://github.com/stranske/Workflows/commit/98f18b8cb57e94ee34ed9a00344a1e3d8a02abd2))
* wire sync-tracker-state library into sync workflows ([#2025](https://github.com/stranske/Workflows/issues/2025)) ([129cfc0](https://github.com/stranske/Workflows/commit/129cfc00ee80ee14ca0860e7fe1a573435653ebc))


### Bug Fixes

* add artifact cache consumer template ([f870067](https://github.com/stranske/Workflows/commit/f87006724d2e6f588038d315f4d3ea23bf00c16d))
* add artifact cache consumer template ([ada487e](https://github.com/stranske/Workflows/commit/ada487ed1410dc7a0fcb395186504cf08971880b))
* address Collab Admin sync review blockers ([8ac4b6f](https://github.com/stranske/Workflows/commit/8ac4b6f73d03ff7d98bd126c20e52e574c38a946))
* address consumer sync review feedback ([9c68799](https://github.com/stranske/Workflows/commit/9c687996e48384e41529dbffb25ac37d0d14f63c))
* address current sync review blockers ([d9a92a4](https://github.com/stranske/Workflows/commit/d9a92a4ff0545eff99b7bf7aada93c6cfbbfaea6))
* address current sync review blockers ([38d53d3](https://github.com/stranske/Workflows/commit/38d53d35018cab2c6352ce5910ec0d2514b45f55))
* address final sync review debt ([#2069](https://github.com/stranske/Workflows/issues/2069)) ([b944e1c](https://github.com/stranske/Workflows/commit/b944e1c6ae70e10fbc612d543957e524b09785fc))
* address refreshed sync review blockers ([#1945](https://github.com/stranske/Workflows/issues/1945)) ([f896bcb](https://github.com/stranske/Workflows/commit/f896bcbf71356eb95128062f53c1a8ccd7bae9d5))
* address replacement sync review blockers ([#2060](https://github.com/stranske/Workflows/issues/2060)) ([e09cfbb](https://github.com/stranske/Workflows/commit/e09cfbb411eabab32448e148ba491675d40e0f22))
* address replacement sync review debt ([3990dcb](https://github.com/stranske/Workflows/commit/3990dcbc47af3ddf1528d69373776744e8cf880c))
* address replacement sync review debt ([12c598a](https://github.com/stranske/Workflows/commit/12c598ad5be15b7e08da0eb44182978e8d0cf87a))
* address sync helper review debt ([50ad3bc](https://github.com/stranske/Workflows/commit/50ad3bca0d53b081e743f2603444ed2888d692e6))
* address sync helper review debt ([45e0058](https://github.com/stranske/Workflows/commit/45e00580ea8e59626e59dea71b0a41bb84959512))
* address sync review automation debt ([#2062](https://github.com/stranske/Workflows/issues/2062)) ([1339094](https://github.com/stranske/Workflows/commit/1339094087e2552adb4be8fc19391a65f6a6dc25))
* address sync review blockers ([#2058](https://github.com/stranske/Workflows/issues/2058)) ([2f3ae1d](https://github.com/stranske/Workflows/commit/2f3ae1dfdacf716ca9d39be9cc05160190765bf0))
* address sync review blockers ([#2059](https://github.com/stranske/Workflows/issues/2059)) ([8b12c11](https://github.com/stranske/Workflows/commit/8b12c11376e4c87f0f3def88c8b34c302d5c4b5a))
* address sync review feedback ([a3b2043](https://github.com/stranske/Workflows/commit/a3b2043b02fb08f2c1dc60f62ff168ea2509cf5e))
* address sync review feedback ([c8253fb](https://github.com/stranske/Workflows/commit/c8253fbc3e10f8a3a74e1b79dce7dd05b54caf80))
* address sync review feedback ([b975c90](https://github.com/stranske/Workflows/commit/b975c900bcb4fa40d9ab04ad6cf78485f7933469))
* address sync review follow-ups ([#2119](https://github.com/stranske/Workflows/issues/2119)) ([f3098b7](https://github.com/stranske/Workflows/commit/f3098b759f619007b4850f52956ef7525273f651))
* address sync review followups ([#2063](https://github.com/stranske/Workflows/issues/2063)) ([be246c1](https://github.com/stranske/Workflows/commit/be246c17ba7041107c4a0fc5c4cf6e6ccaf46505))
* address sync review helper feedback ([#2040](https://github.com/stranske/Workflows/issues/2040)) ([5f2cdce](https://github.com/stranske/Workflows/commit/5f2cdcefbc90142e95a564351f84900315915214))
* address sync review rerun blockers ([598469d](https://github.com/stranske/Workflows/commit/598469d200e8498c131c169d7d319abeaa2c4036))
* address sync review rerun blockers ([186176a](https://github.com/stranske/Workflows/commit/186176ae9398873d41e1bc1781aade98b93ccfbc))
* address sync review source blockers ([#1940](https://github.com/stranske/Workflows/issues/1940)) ([3546ba5](https://github.com/stranske/Workflows/commit/3546ba58036e097e10202e05d49ac20ca6d860d5))
* address sync review source context regressions ([#1957](https://github.com/stranske/Workflows/issues/1957)) ([aae9aaf](https://github.com/stranske/Workflows/commit/aae9aaf0f5abb9041cdf29cd628d89bc53addd73))
* address sync source review blockers ([#1941](https://github.com/stranske/Workflows/issues/1941)) ([e8b35a3](https://github.com/stranske/Workflows/commit/e8b35a3c9216220c2f00dd01de6803798c9785f8))
* align autofix tool pin ownership ([#1971](https://github.com/stranske/Workflows/issues/1971)) ([f185e71](https://github.com/stranske/Workflows/commit/f185e71e4672169088c37a5a16132587045a21ba))
* align weekly metrics review contracts ([31af196](https://github.com/stranske/Workflows/commit/31af196c0530471372ed3ce6c5740caba0bf40fb))
* allow post ci summary path execution ([a03c6ff](https://github.com/stranske/Workflows/commit/a03c6ff48a237a1725df2f34ed0a44d978e70e41))
* allow post ci summary path execution ([5e0c177](https://github.com/stranske/Workflows/commit/5e0c177293ff5e0e67f28a8a96e34b512bd2952f))
* **app-baseline-kit:** ship PEP 561 py.typed marker ([#2204](https://github.com/stranske/Workflows/issues/2204)) ([13f9488](https://github.com/stranske/Workflows/commit/13f94883220bbfb0ca69a4666fb44a49e0ae8172))
* **autofix:** remove invalid workflow_job trigger from consumer template ([#2111](https://github.com/stranske/Workflows/issues/2111)) ([9c0b8fe](https://github.com/stranske/Workflows/commit/9c0b8fe56a3ae867ab8b704675ed1c6f4e683a56))
* avoid packaged test submodule masking ([29b5a38](https://github.com/stranske/Workflows/commit/29b5a38c8206e6de9b2f054744252ef885ad61c2))
* **backplane:** conformance gate skips on missing run envelope ([a16f3c4](https://github.com/stranske/Workflows/commit/a16f3c41e0ce8d22a42711c0dbf7a757599411db))
* bound coverage guard artifact discovery ([#2166](https://github.com/stranske/Workflows/issues/2166)) ([f264f8f](https://github.com/stranske/Workflows/commit/f264f8f4d2e56d46597f6eb9d404ff8153108476))
* bump claude code review action ([#2084](https://github.com/stranske/Workflows/issues/2084)) ([3365ea9](https://github.com/stranske/Workflows/commit/3365ea99cf254fdbe7ec244041a32209cbf42dd9))
* bump claude code review action ([#2147](https://github.com/stranske/Workflows/issues/2147)) ([8748c0b](https://github.com/stranske/Workflows/commit/8748c0b2c7e5854627469cc9073bae160c596fc7))
* bump Codex CLI for gpt-5.5 runs ([e84cd3d](https://github.com/stranske/Workflows/commit/e84cd3dbfc1af85333e6956c4b1f8186f0b7dafa))
* bump shared consumer workflow actions ([#2146](https://github.com/stranske/Workflows/issues/2146)) ([42b3291](https://github.com/stranske/Workflows/commit/42b3291c7a2f2d4b42c7e86116f319ca7d758170))
* bump shared llm dependency pins ([#2149](https://github.com/stranske/Workflows/issues/2149)) ([a450c06](https://github.com/stranske/Workflows/commit/a450c067ee36f630e3c12f45f932ea1cabea9cfc))
* bump synced Claude Code action pin ([#1970](https://github.com/stranske/Workflows/issues/1970)) ([05403e0](https://github.com/stranske/Workflows/commit/05403e0d20069547296171cad4951f8a9b815c1c))
* bump workflow llm anthropic pin ([#2061](https://github.com/stranske/Workflows/issues/2061)) ([7305a59](https://github.com/stranske/Workflows/commit/7305a59b70c54dc97b06bf328e5dd5a6a807e318))
* carry forward sync review followups ([#2117](https://github.com/stranske/Workflows/issues/2117)) ([aa5fca7](https://github.com/stranske/Workflows/commit/aa5fca74c8cf97d74d6847359c580925402f1080))
* cast ci triage llm clients ([#2439](https://github.com/stranske/Workflows/issues/2439)) ([0619452](https://github.com/stranske/Workflows/commit/061945267375b07e3af048440ee9bd1802a825d1))
* centralize checklist placeholder handling ([75c8462](https://github.com/stranske/Workflows/commit/75c8462e543d885f5a398a6d2e47d0767dd61018))
* clarify embedding provider import errors ([4f80749](https://github.com/stranske/Workflows/commit/4f80749627cee044886040427f6f0b1a6a1dbd8a))
* clear stale human blockers on keepalive success ([b01968e](https://github.com/stranske/Workflows/commit/b01968e878c83c83c949e894de5c64c0b4bfb48b))
* close remaining sync review debt ([#2065](https://github.com/stranske/Workflows/issues/2065)) ([bbb552d](https://github.com/stranske/Workflows/commit/bbb552da057ae61d4473d43c4e9305cbed1aabf2))
* collect priority weekly artifacts from producers ([#1946](https://github.com/stranske/Workflows/issues/1946)) ([559c763](https://github.com/stranske/Workflows/commit/559c76326138b8e3fc9720d212747bbe2556ea3f))
* complete metrics NDJSON parser consolidation ([7d1021d](https://github.com/stranske/Workflows/commit/7d1021db9485662bc1bec8db77a43a4229f7773a))
* consolidate 4 local _read_ndjson copies to canonical ndjson_parser ([#2340](https://github.com/stranske/Workflows/issues/2340)) ([c850cbf](https://github.com/stranske/Workflows/commit/c850cbf57ac1f2fa6808cc2ba54c0fa3823523d8))
* count LangSmith trace URL coverage ([#2124](https://github.com/stranske/Workflows/issues/2124)) ([a616da4](https://github.com/stranske/Workflows/commit/a616da4b1f32ae745f1fc2e12da7c7f4cabf5960))
* **cursor:** default cursor-agent to --model auto (stop gpt-5.5 Max API burn) ([#2381](https://github.com/stranske/Workflows/issues/2381)) ([4afc44f](https://github.com/stranske/Workflows/commit/4afc44f33f046597179d66097473897bc05d732f))
* **deps:** regenerate stale requirements.lock + reconcile pytest pin ([#2404](https://github.com/stranske/Workflows/issues/2404)) ([4e5f6fa](https://github.com/stranske/Workflows/commit/4e5f6fa38b5a6dc56656b5b1079d97229b549ad8))
* detect workflow sync feedback context ([#2032](https://github.com/stranske/Workflows/issues/2032)) ([8226332](https://github.com/stranske/Workflows/commit/8226332fd9e28145d7c2440ec3a464357a3901f4))
* dispose draft keepalive PRs ([42dcbe8](https://github.com/stranske/Workflows/commit/42dcbe8341656e395a224af981a22d19feb5f50f))
* dispose draft keepalive PRs ([7b0d88b](https://github.com/stranske/Workflows/commit/7b0d88bf8097cf85faf58f62ce3fc123a6f945b3))
* **docs:** register agents-keepalive-sweep.yml in workflow inventories + EXPECTED_NAMES ([#2286](https://github.com/stranske/Workflows/issues/2286)) ([c22c889](https://github.com/stranske/Workflows/commit/c22c889a637275fb101de7bceee332b0e2490100))
* drop placeholder checklist rows ([f6cea45](https://github.com/stranske/Workflows/commit/f6cea4550208687bf62561c35d186840f09b7e82))
* enforce Health 74 template drift guard ([#2358](https://github.com/stranske/Workflows/issues/2358)) ([88d7850](https://github.com/stranske/Workflows/commit/88d785032302e8cc663cd096f5bea47a85f403b7)), closes [#2344](https://github.com/stranske/Workflows/issues/2344)
* fall back to assembled claude prompt path ([#2067](https://github.com/stranske/Workflows/issues/2067)) ([84e7196](https://github.com/stranske/Workflows/commit/84e71963921e3e703f7e07fb90e991f7a3a6b205))
* finaliseSkip writes skip-count marker comment (issue [#2325](https://github.com/stranske/Workflows/issues/2325)) ([#2332](https://github.com/stranske/Workflows/issues/2332)) ([b5a326b](https://github.com/stranske/Workflows/commit/b5a326b0516f3c3b6b3773406208f2c5698143d9))
* group runtime dependency bumps ([7c07a3a](https://github.com/stranske/Workflows/commit/7c07a3ada881a542e10d94247013975f4889a854))
* group workflow llm dependency pins ([#2083](https://github.com/stranske/Workflows/issues/2083)) ([c6f2c49](https://github.com/stranske/Workflows/commit/c6f2c49d13a000bc69b9f7015ce80566cddc083b))
* **guard:** allow Wave 0 deprecated-workflow removals through Health 45 guard ([#2007](https://github.com/stranske/Workflows/issues/2007)) ([9a87e88](https://github.com/stranske/Workflows/commit/9a87e88315550c8f246817bb77e665f6d6c9d267))
* harden issue PR context marker decoding ([fd74ac9](https://github.com/stranske/Workflows/commit/fd74ac90fc51c23d4df0b7666622c6ac2688dbcb))
* harden pytest config discovery ([#2227](https://github.com/stranske/Workflows/issues/2227)) ([2a89714](https://github.com/stranske/Workflows/commit/2a89714b84903864def14a373de040147089c63d))
* harden pytest config pythonpath detection ([#2231](https://github.com/stranske/Workflows/issues/2231)) ([60ddb56](https://github.com/stranske/Workflows/commit/60ddb5615a7f1eabce1c5a52e3d0ee6df96ce1c3))
* harden sync review context storage ([3ec58b7](https://github.com/stranske/Workflows/commit/3ec58b79c2d54b0c3c13b9ba64ddc05fb541af17))
* harden sync review source fixes ([3156439](https://github.com/stranske/Workflows/commit/3156439a64571bde3e8a9ba655fb2b00b92a0849))
* harden synced dependency tooling ([08efd8a](https://github.com/stranske/Workflows/commit/08efd8ad97f9040a2db12c9167fda66648e30693))
* harden synced metrics parser ([5646eec](https://github.com/stranske/Workflows/commit/5646eec72d8a26c1bb053d602c977153c74cfadc))
* harden synced metrics parser ([4590511](https://github.com/stranske/Workflows/commit/459051114fd11b1a930ea04d0344e69dbad7f359))
* harden synced post-ci helpers ([#2433](https://github.com/stranske/Workflows/issues/2433)) ([adcfb62](https://github.com/stranske/Workflows/commit/adcfb6297a1243e1282eefc107e86fe2c3fe8a32))
* harden synced runner helpers ([#2044](https://github.com/stranske/Workflows/issues/2044)) ([2e359bb](https://github.com/stranske/Workflows/commit/2e359bbf806cd2871d608dc10475e3b2d2d81dcb))
* harden tracker matching and eligibility checkout ([#2121](https://github.com/stranske/Workflows/issues/2121)) ([40d5594](https://github.com/stranske/Workflows/commit/40d5594478a15aaa02c86d80d17ab5a243b0a7c6))
* **health-74:** re-baseline 7 stale template-drift allowlist entries ([#2397](https://github.com/stranske/Workflows/issues/2397)) ([f6378d5](https://github.com/stranske/Workflows/commit/f6378d53a36192ee1a17c9588be7c67a5b5df18c))
* ignore test helper modules in dependency sync ([#2221](https://github.com/stranske/Workflows/issues/2221)) ([221a83f](https://github.com/stranske/Workflows/commit/221a83f7799169d25da52aff4e26b1c82b103bd4))
* include manifest path in contract load errors ([#2218](https://github.com/stranske/Workflows/issues/2218)) ([0833781](https://github.com/stranske/Workflows/commit/083378150435ce77df939ce9d3a5274029084ccf))
* infer agent from branch before falling back to default ([91fda11](https://github.com/stranske/Workflows/commit/91fda1154140ed40fc5d195fe4c1e406e5263e72))
* **integration:** sync pytest template pin ([#2432](https://github.com/stranske/Workflows/issues/2432)) ([c9890a4](https://github.com/stranske/Workflows/commit/c9890a41ccd38bb89c0bdd3bf776c77d6f707d20))
* **issue-pr-context:** floor token estimate at chars/4 to honor budget on compressible inputs ([#2035](https://github.com/stranske/Workflows/issues/2035)) ([14712a7](https://github.com/stranske/Workflows/commit/14712a74486e8cc0325e7a818896dd75b32865ec))
* keep autofix pins out of template sync ([4a242d0](https://github.com/stranske/Workflows/commit/4a242d0dee51ed00e3a271e3441af475ffbb0597))
* keep dev tool sync pins exact ([#2438](https://github.com/stranske/Workflows/issues/2438)) ([2e6a216](https://github.com/stranske/Workflows/commit/2e6a216df056fddbea5fbb91171288137485fb4c))
* keep OpenAI embedding api key runtime-compatible ([d6671de](https://github.com/stranske/Workflows/commit/d6671de8acc0e2116ff750242503d71abeed5e5f))
* keep OpenAI embedding api key runtime-compatible ([ed2b6d1](https://github.com/stranske/Workflows/commit/ed2b6d12b00eb2ba419ca562744195e03132f44b))
* keep OpenAI embedding key typed ([dac84c9](https://github.com/stranske/Workflows/commit/dac84c9ea5fb5a3269de9ce10caa134d16f57886))
* keep packaged test helper detection ([f375fd1](https://github.com/stranske/Workflows/commit/f375fd1c92f6cb0569f4c793dd1885eb49e698f2))
* keep synced metrics script self-contained ([6456318](https://github.com/stranske/Workflows/commit/6456318693452d93e6e4be49edb4f82ba62e883a))
* keep synced metrics script self-contained ([ca668dd](https://github.com/stranske/Workflows/commit/ca668dd1d60b54742ef3a94edfa96b7ef857e648))
* keepalive no-checklist handling + state-fingerprint 401/403 fallback ([#2010](https://github.com/stranske/Workflows/issues/2010)) ([3e95db2](https://github.com/stranske/Workflows/commit/3e95db222c008dacb5eedb7f74d5c6c288bf494b))
* **keepalive:** bound completed run-cap lookback ([#2322](https://github.com/stranske/Workflows/issues/2322)) ([0af9af7](https://github.com/stranske/Workflows/commit/0af9af7babd27ce1c5e3664149f610b83f9e12f6))
* **keepalive:** honor dry-run for post-work mutations ([#2269](https://github.com/stranske/Workflows/issues/2269)) ([#2293](https://github.com/stranske/Workflows/issues/2293)) ([d82b31b](https://github.com/stranske/Workflows/commit/d82b31b2a72d33635fda5c9f456f2decd8c78dff))
* **keepalive:** normaliseConfig preserves verifier_agent / progress_review_threshold / complete_gate_failure_rounds ([#2329](https://github.com/stranske/Workflows/issues/2329)) ([72e7551](https://github.com/stranske/Workflows/commit/72e75514601b68e2e8c7105c987d31da8bc5db4c))
* **langsmith:** stop zero-signal dashboard churn ([#2273](https://github.com/stranske/Workflows/issues/2273)) ([f5fcb08](https://github.com/stranske/Workflows/commit/f5fcb088dbca9cadd5ac0292e8b1dcfc0fc10ee0))
* **maint-65:** add idempotent label docs sync tests ([#1992](https://github.com/stranske/Workflows/issues/1992)) ([d5fd721](https://github.com/stranske/Workflows/commit/d5fd721f4039f5c4222cf03167d6db358560a3cc))
* **maint-69:** open ops issue on sync failure ([#1977](https://github.com/stranske/Workflows/issues/1977)) ([256b29c](https://github.com/stranske/Workflows/commit/256b29ca07a2b8fd6f566f55097eabb674457f5b))
* **maint:** use published action versions in bootstrap workflow ([edf3125](https://github.com/stranske/Workflows/commit/edf3125455a1241f22f19042d43f2944144920f1))
* narrow workflow sync acceptance markers ([68841e0](https://github.com/stranske/Workflows/commit/68841e01bead5fe8d60e9fb4270b8865cb9def5f))
* narrow workflow sync acceptance markers ([01a009b](https://github.com/stranske/Workflows/commit/01a009b5d156fa17216d00d616909020fe69299e))
* pass OpenAI embeddings api key as SecretStr ([7761664](https://github.com/stranske/Workflows/commit/77616646727b5ff8a96e3ce74a8f19ecaff71502))
* pass OpenAI embeddings api key as SecretStr ([aa6f19a](https://github.com/stranske/Workflows/commit/aa6f19a0022e396aa2131cc4a78d77dcbfe320f6))
* pass OpenAI embeddings api key as string ([#2255](https://github.com/stranske/Workflows/issues/2255)) ([ee3ef5a](https://github.com/stranske/Workflows/commit/ee3ef5a07526baae974431e9fd40ad4a32895ed9))
* pass OpenAI embeddings api key correctly ([#2253](https://github.com/stranske/Workflows/issues/2253)) ([220e4d5](https://github.com/stranske/Workflows/commit/220e4d503270402f9ab647f40359b9ea770308d9))
* pass PR number to fingerprint persistence ([8daf535](https://github.com/stranske/Workflows/commit/8daf535b83dba502dfd0a290417f4856456bb536))
* pin reusable ci workflows checkout ref ([#2068](https://github.com/stranske/Workflows/issues/2068)) ([1495e2d](https://github.com/stranske/Workflows/commit/1495e2d71e292708d5b41da7cb6cec4f8f806ebd))
* prefer gpt-5.5 for chatgpt codex runs ([#2239](https://github.com/stranske/Workflows/issues/2239)) ([b88c06d](https://github.com/stranske/Workflows/commit/b88c06d19ecf49c441a01560aae61fe10a679b50))
* preserve label-only tracker matching ([#2120](https://github.com/stranske/Workflows/issues/2120)) ([f5e74e0](https://github.com/stranske/Workflows/commit/f5e74e0f1cdf95e8d237d12cdc63bbf53f1f6439))
* preserve metrics after partial parse errors ([44d51b7](https://github.com/stranske/Workflows/commit/44d51b72f58af2242821fae89108ea2c8d4d2d2c))
* preserve metrics after partial parse errors ([088fd4f](https://github.com/stranske/Workflows/commit/088fd4f8bd40479ac83452833a7442a4e4f30eb8))
* read pytest pythonpath configs ([#2226](https://github.com/stranske/Workflows/issues/2226)) ([1889240](https://github.com/stranske/Workflows/commit/18892408ec48b75a020f49435add3abec4be57c0))
* refine packaged test module detection ([#2225](https://github.com/stranske/Workflows/issues/2225)) ([d0a03fc](https://github.com/stranske/Workflows/commit/d0a03fccf2d7417ee2f6dd1179b0ad9cf42a39c1))
* refine test helper dependency detection ([#2222](https://github.com/stranske/Workflows/issues/2222)) ([edca117](https://github.com/stranske/Workflows/commit/edca1176fcce7cbb661e8b639c6f891863d460af))
* require coverage artifacts for coverage guard run ([#2164](https://github.com/stranske/Workflows/issues/2164)) ([c3f0074](https://github.com/stranske/Workflows/commit/c3f00747347439f9bc6f023734df6f8b7aa682c9))
* require tracker identity markers ([#2050](https://github.com/stranske/Workflows/issues/2050)) ([b68d433](https://github.com/stranske/Workflows/commit/b68d433a1f21a6bf420d98ccfad0c650606febb8))
* resolve pythonpath review debt ([#2232](https://github.com/stranske/Workflows/issues/2232)) ([b5491d8](https://github.com/stranske/Workflows/commit/b5491d83a1ef746a37e085ac8a6a80dc2ad62949))
* resolve remaining sync review debt ([6d24b9a](https://github.com/stranske/Workflows/commit/6d24b9a0fd855df3bcec9c55b9fbcd5e26fce02f))
* resolve reusable CI helper checkouts to the pinned ref ([#2346](https://github.com/stranske/Workflows/issues/2346)) ([901210f](https://github.com/stranske/Workflows/commit/901210fe0b09dec38d43c0756cc34c0dd1235330))
* resolve sync helper review debt ([610531f](https://github.com/stranske/Workflows/commit/610531f9d9f2892d22ae5b67df31d05ab3435e98))
* resolve sync helper review debt ([b683275](https://github.com/stranske/Workflows/commit/b683275a9a32a1b8253fc620f9ed3c7584532322))
* resolve sync review followup markers ([c2065bd](https://github.com/stranske/Workflows/commit/c2065bdf597d9e9c08e3cb59a15cd88db4686443))
* resolve sync tracker review debt ([e863c86](https://github.com/stranske/Workflows/commit/e863c860e6d4fffdf2863adf489ae914ad6e3306))
* resolve sync tracker review debt ([bb4d1b9](https://github.com/stranske/Workflows/commit/bb4d1b95248c758f62874494bc115639ed1c7ea8))
* resolve synced API client review debt ([#2250](https://github.com/stranske/Workflows/issues/2250)) ([47cc9bb](https://github.com/stranske/Workflows/commit/47cc9bbc8365faa6f0c7869fd64c1e69a6eda20d))
* resolve synced review debt ([#2248](https://github.com/stranske/Workflows/issues/2248)) ([28ef54c](https://github.com/stranske/Workflows/commit/28ef54ccfac96ef4899536d18eb5b76f6563b29f))
* resolve synced script type hygiene ([551f804](https://github.com/stranske/Workflows/commit/551f804fa083ed5003866b4a391ded2379d05835))
* resolve synced typecheck and gate summary failures ([c989974](https://github.com/stranske/Workflows/commit/c989974d7f676d3acbb6ccaf0e667afa6aca0184))
* resolve WORKFLOWS_STEWARD from env or module location in round2_runner ([#2331](https://github.com/stranske/Workflows/issues/2331)) ([6f80da4](https://github.com/stranske/Workflows/commit/6f80da4f87b9ff818b8fbaa86cce36dbba243058))
* retain langsmith fleet rollup artifact ([#2424](https://github.com/stranske/Workflows/issues/2424)) ([4744865](https://github.com/stranske/Workflows/commit/4744865dd6e59bcbaf6e43dd8e4ae8e9b1c136ce))
* route lock-held instructions to skip in keepalive worker gate ([#2330](https://github.com/stranske/Workflows/issues/2330)) ([af245c2](https://github.com/stranske/Workflows/commit/af245c261bf995439400564d4fccb0c4e97c9f3f))
* sanitize auto-pilot LangSmith env exports ([#2125](https://github.com/stranske/Workflows/issues/2125)) ([93a6c29](https://github.com/stranske/Workflows/commit/93a6c29c9fec486356cf5dd0a01db40177708efd))
* satisfy reusable ci scope mypy ([66e29b2](https://github.com/stranske/Workflows/commit/66e29b2a304168c228987840175c7df26ad0c45f))
* satisfy reusable ci scope mypy ([06166d9](https://github.com/stranske/Workflows/commit/06166d9c0dd483d037c66304a4c5c7abbfb97776))
* satisfy sync criterion ruff lint ([72e3bb4](https://github.com/stranske/Workflows/commit/72e3bb479439dbdbe8cd015608f74b24e07aad9e))
* satisfy sync criterion ruff lint ([ec518ad](https://github.com/stranske/Workflows/commit/ec518adbf5e29242eb50617bbd7c96fb83a1b30c))
* **security:** harden dependency bot actor checks ([#2429](https://github.com/stranske/Workflows/issues/2429)) ([5025c34](https://github.com/stranske/Workflows/commit/5025c34e7da551f266a462c6b644822d98c046e4))
* **selftest:** treat skipped zero-scenario runs as a clean pass ([#2307](https://github.com/stranske/Workflows/issues/2307)) ([a2c839a](https://github.com/stranske/Workflows/commit/a2c839aa3e3541272cb988485fe6a7c3c70d853b))
* simplify embedding provider model support ([#2252](https://github.com/stranske/Workflows/issues/2252)) ([476290c](https://github.com/stranske/Workflows/commit/476290c36aed3e2138298ba6fcb571368eeeac08))
* size round-2 subprocess timeout to full multi-turn budget ([#2334](https://github.com/stranske/Workflows/issues/2334)) ([8eb8a86](https://github.com/stranske/Workflows/commit/8eb8a86f78937299d69cc95504a1973c6f57d58f)), closes [#2326](https://github.com/stranske/Workflows/issues/2326)
* skip trip-planner vendored node modules sync ([#1969](https://github.com/stranske/Workflows/issues/1969)) ([809ee94](https://github.com/stranske/Workflows/commit/809ee94a1e15f0f65008fd6b2c838c22cb75559a))
* spawn agent in new session and use killpg to terminate process group ([#2333](https://github.com/stranske/Workflows/issues/2333)) ([6e7d3ab](https://github.com/stranske/Workflows/commit/6e7d3ab4465a0bdad12a9e46e10d4f43321fa108))
* sync gate summary helper to consumers ([#2427](https://github.com/stranske/Workflows/issues/2427)) ([dc55958](https://github.com/stranske/Workflows/commit/dc55958f8d7dd9eae35af202193df0d24be23eb0))
* sync integration dev tool pins ([#2436](https://github.com/stranske/Workflows/issues/2436)) ([f1babd5](https://github.com/stranske/Workflows/commit/f1babd519099c6705513b7b057b4fb72be45c013))
* sync reference pack helper to consumers ([d157bc1](https://github.com/stranske/Workflows/commit/d157bc1d800b30bf9b0da3d2927da1176342ed70))
* sync reference pack helper to consumers ([d2051ad](https://github.com/stranske/Workflows/commit/d2051ad8b2f401a0d313668e25d9ab3435611d26))
* **sync:** keep Template create-only workflows current ([a4968aa](https://github.com/stranske/Workflows/commit/a4968aaf2fff456b333f4874cd94e3f8b796ffa1))
* **sync:** manage docs/SETUP_CHECKLIST.md via the consumer sync manifest ([#2168](https://github.com/stranske/Workflows/issues/2168)) ([6c539be](https://github.com/stranske/Workflows/commit/6c539bea3232ae494d4d23f623a46ee5331965ad))
* **sync:** retire legacy consumer orchestrator ([#2163](https://github.com/stranske/Workflows/issues/2163)) ([08607f6](https://github.com/stranske/Workflows/commit/08607f6553ee4b376326c59385f0164b9c6f20f1))
* **templates:** add error_classifier.js to sparse-checkout in 5 consumer workflows ([#2398](https://github.com/stranske/Workflows/issues/2398)) ([07e521b](https://github.com/stranske/Workflows/commit/07e521b5044e75c746fbee37c8fc354ff083ecaf))
* **template:** unblock consumer-repo bootstrap (default_workflow_permissions, ci.yml pull_request trigger, guard allowlist) ([#2157](https://github.com/stranske/Workflows/issues/2157)) ([fe0dbbb](https://github.com/stranske/Workflows/commit/fe0dbbbbb2378c1f1cf22640d24ede4531ee84f7))
* type ci triage llm client ([#2437](https://github.com/stranske/Workflows/issues/2437)) ([7267107](https://github.com/stranske/Workflows/commit/726710701c872f70fb6d5325816e7ec862089097))
* unblock app baseline kit typecheck ([#2215](https://github.com/stranske/Workflows/issues/2215)) ([b902b42](https://github.com/stranske/Workflows/commit/b902b42fb1c8f19fcd1312115f23807508bc90f5))
* unblock dev version sync freshness reporting ([#1974](https://github.com/stranske/Workflows/issues/1974)) ([f9dbb10](https://github.com/stranske/Workflows/commit/f9dbb105cb3a639f83224500489fb7eb93155a2c))
* unblock renovate workflow updates ([#2426](https://github.com/stranske/Workflows/issues/2426)) ([dc781a8](https://github.com/stranske/Workflows/commit/dc781a85f1c12baa089f264e7fb25ea06b690857))
* unblock sync template gate failures ([#2217](https://github.com/stranske/Workflows/issues/2217)) ([6c97b27](https://github.com/stranske/Workflows/commit/6c97b27fb653923bd430cdd0f35ffdc27d00d95f))
* use canonical setup checklist maintenance link ([#2216](https://github.com/stranske/Workflows/issues/2216)) ([e2f4fde](https://github.com/stranske/Workflows/commit/e2f4fde21ac787772c8e9f4f8e551498bc543ade))
* use local eligibility action in workflows ([#2116](https://github.com/stranske/Workflows/issues/2116)) ([c5924e6](https://github.com/stranske/Workflows/commit/c5924e6ede6ca3e151e5d24dd09bd3986d9d0483))
* **verifier:** floor verdict at CONCERNS when CI failed on merge commit ([#2271](https://github.com/stranske/Workflows/issues/2271)) ([ec5fd58](https://github.com/stranske/Workflows/commit/ec5fd5862013c03c29f16e36d91bee45807f690a))
* **verifier:** include retry classifier in sparse checkouts ([c5ae1f5](https://github.com/stranske/Workflows/commit/c5ae1f5f7370504f74ee475b197117cb1824c739))
* **verifier:** pass checked PR number to reusable run ([e44246e](https://github.com/stranske/Workflows/commit/e44246ec1cdcfdccaf8c5e28ef7f42b87dce0ad4))
* **workflows:** error_classifier.js in root sparse-checkouts (+ green up the two pre-existing CI failures) ([#2402](https://github.com/stranske/Workflows/issues/2402)) ([494a262](https://github.com/stranske/Workflows/commit/494a2620485b7c18b3b77be62e329bb8504825d6))

## [1.10.0](https://github.com/stranske/Workflows/compare/v1.9.0...v1.10.0) (2026-06-18)


### Features

* **#2336:** add agent-stub garbage collector (prune_agent_stubs.py + maint-84) ([#2339](https://github.com/stranske/Workflows/issues/2339)) ([e43b361](https://github.com/stranske/Workflows/commit/e43b36147923303e27daca30d13ff2f8a0dbf8a4))
* add agent-event-eligibility composite action ([8c7c215](https://github.com/stranske/Workflows/commit/8c7c215cc2a88605684e357d7a53443dc07dcb3a))
* add artifact-cache composite action ([154d5a2](https://github.com/stranske/Workflows/commit/154d5a2e45a4d5428f4545d448a0d7a23a25e1fe))
* add deterministic docs-drift detector (scripts/check_docs_drift.py) ([#2416](https://github.com/stranske/Workflows/issues/2416)) ([c38cdd6](https://github.com/stranske/Workflows/commit/c38cdd6a0b27c60c9adf3d6ea3d2640084048d59))
* add issue-pr-context-assembly helper with token budget caps ([b0a0bc9](https://github.com/stranske/Workflows/commit/b0a0bc9eb5665d3013640157ccdd435eaf73e7bb))
* add path-classifier action ([#2000](https://github.com/stranske/Workflows/issues/2000)) ([c914b9a](https://github.com/stranske/Workflows/commit/c914b9ae05583862a9dcfad5982b4a754889852d))
* add release-please for automated releases ([#2408](https://github.com/stranske/Workflows/issues/2408)) ([4e380d1](https://github.com/stranske/Workflows/commit/4e380d18ed1825156ed6a308a5de3547f3ea47f2))
* add reusable-ci-scope helper for changed-input scenario selection ([6f8c388](https://github.com/stranske/Workflows/commit/6f8c388ef96a8275e101ac71d220dedcb10fe740))
* add Semgrep CE security scan (health-52-semgrep.yml) ([#2375](https://github.com/stranske/Workflows/issues/2375)) ([165f019](https://github.com/stranske/Workflows/commit/165f019bcc2bb4855dac00a7b39681ea3517f6c3))
* add shared runner library for prompt assembly + dispatch debounce ([#2024](https://github.com/stranske/Workflows/issues/2024)) ([cd18b3e](https://github.com/stranske/Workflows/commit/cd18b3e761d6483ec96a1d05a17b4712e5bb0ae3))
* add shared verifier config module ([#2038](https://github.com/stranske/Workflows/issues/2038)) ([7952540](https://github.com/stranske/Workflows/commit/7952540763fe342531e91b73eec1aea25eb28cde))
* add state-fingerprint shared helper for unchanged-state skip ([#1998](https://github.com/stranske/Workflows/issues/1998)) ([ac4b539](https://github.com/stranske/Workflows/commit/ac4b539c324c54ee8b53b0b57be389ee700413da))
* add sync-tracker-state shared library ([7e0c7ee](https://github.com/stranske/Workflows/commit/7e0c7eea16fe30b52124d75c86402616f747e242))
* add sync-tracker-state shared library ([89af857](https://github.com/stranske/Workflows/commit/89af8579f88c3ff7522780eb0ac85caf15d6f8d8))
* **agents:** add Cursor as a keepalive coding agent ([#2317](https://github.com/stranske/Workflows/issues/2317)) ([c505126](https://github.com/stranske/Workflows/commit/c50512601f8511951f2f8cb6549f8f33c94ec3b1))
* **agents:** add Gemini as a keepalive coding agent ([37aa314](https://github.com/stranske/Workflows/commit/37aa31432df0343c898056177c1d0be719ea4046))
* **agents:** wire agent:cursor into the autofix loop (Phase 1b) ([#2321](https://github.com/stranske/Workflows/issues/2321)) ([dbd9985](https://github.com/stranske/Workflows/commit/dbd998579752c0e06f4a429c418969c25430543e))
* **baseline-kit:** JSON/API response snapshot helper (api-snapshot modality) ([#2207](https://github.com/stranske/Workflows/issues/2207)) ([ea8ab51](https://github.com/stranske/Workflows/commit/ea8ab51fe05adb11087c29d0c669814ee50c39c9))
* **ci:** add maint-48 monthly docs-drift audit (seeds a scoped lane-actionable issue) ([#2367](https://github.com/stranske/Workflows/issues/2367)) ([d802198](https://github.com/stranske/Workflows/commit/d802198778bbfecf87904dbf1b4f079cf535959c))
* **ci:** add OpenSSF Scorecard report-only workflow ([#2376](https://github.com/stranske/Workflows/issues/2376)) ([#2377](https://github.com/stranske/Workflows/issues/2377)) ([d901069](https://github.com/stranske/Workflows/commit/d901069f322190b50a2b13540f539baadb267dc2))
* **ci:** add reusable cross-repo smoke workflow ([#2378](https://github.com/stranske/Workflows/issues/2378)) ([036af6c](https://github.com/stranske/Workflows/commit/036af6c05ac4d2f70e87bbd55c3cbaf2e8720220))
* extract auto-pilot transition logic ([#2051](https://github.com/stranske/Workflows/issues/2051)) ([a7bea98](https://github.com/stranske/Workflows/commit/a7bea98803b51d5354f6aac1111c71c5c0373ec7))
* **keepalive:** enforce pause/needs-human guardrails in the loop + level-based sweep ([#2267](https://github.com/stranske/Workflows/issues/2267)) ([#2283](https://github.com/stranske/Workflows/issues/2283)) ([b27df78](https://github.com/stranske/Workflows/commit/b27df78d2b5f28b833f1feefacd91a49d6d5ffeb))
* **maint:** automate fresh-consumer bootstrap GitHub-settings toggles ([#2170](https://github.com/stranske/Workflows/issues/2170)) ([#2171](https://github.com/stranske/Workflows/issues/2171)) ([31cd968](https://github.com/stranske/Workflows/commit/31cd968f3afaf9dc5d72de35afc59ce5b5fff36f))
* register stranske/learning-management-system as first-party consumer ([#2156](https://github.com/stranske/Workflows/issues/2156)) ([a0354c3](https://github.com/stranske/Workflows/commit/a0354c32b35a7c8650a0c5a68cd6775560a794d5))
* **repo-review:** cycle-bind blanket approvals (stale-feedback guard) ([#2272](https://github.com/stranske/Workflows/issues/2272) core) ([#2285](https://github.com/stranske/Workflows/issues/2285)) ([d2488e5](https://github.com/stranske/Workflows/commit/d2488e56fd4cb6838155c05453c6892d300f528b))
* **test:** add bot comment handler fixture coverage ([#2047](https://github.com/stranske/Workflows/issues/2047)) ([9bea92b](https://github.com/stranske/Workflows/commit/9bea92b2a0820719f459e751a448736a1e264704))
* **test:** add contract fixtures for reusable-10-ci-python inputs and artifacts ([#2055](https://github.com/stranske/Workflows/issues/2055)) ([63dc635](https://github.com/stranske/Workflows/commit/63dc635bdd6f9efdcfa44b7f790838004157119b))
* **test:** add fixture coverage for maint-50 tool-version parsing ([#2054](https://github.com/stranske/Workflows/issues/2054)) ([7364038](https://github.com/stranske/Workflows/commit/7364038c84ca597d9d0c8d068e926ba77bc651fd))
* **test:** add issue intake import fixtures ([#2053](https://github.com/stranske/Workflows/issues/2053)) ([6f96675](https://github.com/stranske/Workflows/commit/6f966752317b523305d36dbc3422353852cbef78))
* validate agent registry capacity blocks ([#2353](https://github.com/stranske/Workflows/issues/2353)) ([7d01d66](https://github.com/stranske/Workflows/commit/7d01d669128891cc3257da98e0098752b8a3dd80))
* wire agent-event-eligibility into 8 event-no-op-gate workflows ([#2003](https://github.com/stranske/Workflows/issues/2003)) ([6132c28](https://github.com/stranske/Workflows/commit/6132c28b6a9daef62e4a36f5abda716b1be67b48))
* wire artifact-cache into workflows ([#2042](https://github.com/stranske/Workflows/issues/2042)) ([ba538b0](https://github.com/stranske/Workflows/commit/ba538b0ef3c6f5a323c2fc8ff1ce633b1de25a71))
* wire issue-pr-context-assembly into 5 workflows ([#2026](https://github.com/stranske/Workflows/issues/2026)) ([fdb4c0f](https://github.com/stranske/Workflows/commit/fdb4c0f7ba1b54b7965212c3d27796a8bd640e99))
* wire path-classifier into 4 first-party CI gate workflows (Workflows-side) ([#2001](https://github.com/stranske/Workflows/issues/2001)) ([0e0674d](https://github.com/stranske/Workflows/commit/0e0674d28914e6aab3b434619a8a1d9eecdce149))
* wire reusable-ci-scope into 4 reusable-CI workflows ([#2043](https://github.com/stranske/Workflows/issues/2043)) ([c5c29ac](https://github.com/stranske/Workflows/commit/c5c29acf03a96b7f81ed5919b5d646d33f52e929))
* wire runner library into workflows ([#2027](https://github.com/stranske/Workflows/issues/2027)) ([f12a97b](https://github.com/stranske/Workflows/commit/f12a97b1bbbe684b20eb07c892100b63ce4e38b0))
* wire shared verifier config ([#2041](https://github.com/stranske/Workflows/issues/2041)) ([6bfb733](https://github.com/stranske/Workflows/commit/6bfb733d277a8132c5f1b2b98a77740c2906400e))
* wire state-fingerprint into 6 unchanged-state-skip workflows ([#2002](https://github.com/stranske/Workflows/issues/2002)) ([98f18b8](https://github.com/stranske/Workflows/commit/98f18b8cb57e94ee34ed9a00344a1e3d8a02abd2))
* wire sync-tracker-state library into sync workflows ([#2025](https://github.com/stranske/Workflows/issues/2025)) ([129cfc0](https://github.com/stranske/Workflows/commit/129cfc00ee80ee14ca0860e7fe1a573435653ebc))


### Bug Fixes

* add artifact cache consumer template ([f870067](https://github.com/stranske/Workflows/commit/f87006724d2e6f588038d315f4d3ea23bf00c16d))
* add artifact cache consumer template ([ada487e](https://github.com/stranske/Workflows/commit/ada487ed1410dc7a0fcb395186504cf08971880b))
* address Collab Admin sync review blockers ([8ac4b6f](https://github.com/stranske/Workflows/commit/8ac4b6f73d03ff7d98bd126c20e52e574c38a946))
* address consumer sync review feedback ([9c68799](https://github.com/stranske/Workflows/commit/9c687996e48384e41529dbffb25ac37d0d14f63c))
* address current sync review blockers ([d9a92a4](https://github.com/stranske/Workflows/commit/d9a92a4ff0545eff99b7bf7aada93c6cfbbfaea6))
* address current sync review blockers ([38d53d3](https://github.com/stranske/Workflows/commit/38d53d35018cab2c6352ce5910ec0d2514b45f55))
* address final sync review debt ([#2069](https://github.com/stranske/Workflows/issues/2069)) ([b944e1c](https://github.com/stranske/Workflows/commit/b944e1c6ae70e10fbc612d543957e524b09785fc))
* address refreshed sync review blockers ([#1945](https://github.com/stranske/Workflows/issues/1945)) ([f896bcb](https://github.com/stranske/Workflows/commit/f896bcbf71356eb95128062f53c1a8ccd7bae9d5))
* address replacement sync review blockers ([#2060](https://github.com/stranske/Workflows/issues/2060)) ([e09cfbb](https://github.com/stranske/Workflows/commit/e09cfbb411eabab32448e148ba491675d40e0f22))
* address replacement sync review debt ([3990dcb](https://github.com/stranske/Workflows/commit/3990dcbc47af3ddf1528d69373776744e8cf880c))
* address replacement sync review debt ([12c598a](https://github.com/stranske/Workflows/commit/12c598ad5be15b7e08da0eb44182978e8d0cf87a))
* address sync helper review debt ([50ad3bc](https://github.com/stranske/Workflows/commit/50ad3bca0d53b081e743f2603444ed2888d692e6))
* address sync helper review debt ([45e0058](https://github.com/stranske/Workflows/commit/45e00580ea8e59626e59dea71b0a41bb84959512))
* address sync review automation debt ([#2062](https://github.com/stranske/Workflows/issues/2062)) ([1339094](https://github.com/stranske/Workflows/commit/1339094087e2552adb4be8fc19391a65f6a6dc25))
* address sync review blockers ([#2058](https://github.com/stranske/Workflows/issues/2058)) ([2f3ae1d](https://github.com/stranske/Workflows/commit/2f3ae1dfdacf716ca9d39be9cc05160190765bf0))
* address sync review blockers ([#2059](https://github.com/stranske/Workflows/issues/2059)) ([8b12c11](https://github.com/stranske/Workflows/commit/8b12c11376e4c87f0f3def88c8b34c302d5c4b5a))
* address sync review feedback ([a3b2043](https://github.com/stranske/Workflows/commit/a3b2043b02fb08f2c1dc60f62ff168ea2509cf5e))
* address sync review feedback ([c8253fb](https://github.com/stranske/Workflows/commit/c8253fbc3e10f8a3a74e1b79dce7dd05b54caf80))
* address sync review feedback ([b975c90](https://github.com/stranske/Workflows/commit/b975c900bcb4fa40d9ab04ad6cf78485f7933469))
* address sync review follow-ups ([#2119](https://github.com/stranske/Workflows/issues/2119)) ([f3098b7](https://github.com/stranske/Workflows/commit/f3098b759f619007b4850f52956ef7525273f651))
* address sync review followups ([#2063](https://github.com/stranske/Workflows/issues/2063)) ([be246c1](https://github.com/stranske/Workflows/commit/be246c17ba7041107c4a0fc5c4cf6e6ccaf46505))
* address sync review helper feedback ([#2040](https://github.com/stranske/Workflows/issues/2040)) ([5f2cdce](https://github.com/stranske/Workflows/commit/5f2cdcefbc90142e95a564351f84900315915214))
* address sync review rerun blockers ([598469d](https://github.com/stranske/Workflows/commit/598469d200e8498c131c169d7d319abeaa2c4036))
* address sync review rerun blockers ([186176a](https://github.com/stranske/Workflows/commit/186176ae9398873d41e1bc1781aade98b93ccfbc))
* address sync review source blockers ([#1940](https://github.com/stranske/Workflows/issues/1940)) ([3546ba5](https://github.com/stranske/Workflows/commit/3546ba58036e097e10202e05d49ac20ca6d860d5))
* address sync review source context regressions ([#1957](https://github.com/stranske/Workflows/issues/1957)) ([aae9aaf](https://github.com/stranske/Workflows/commit/aae9aaf0f5abb9041cdf29cd628d89bc53addd73))
* address sync source review blockers ([#1941](https://github.com/stranske/Workflows/issues/1941)) ([e8b35a3](https://github.com/stranske/Workflows/commit/e8b35a3c9216220c2f00dd01de6803798c9785f8))
* align autofix tool pin ownership ([#1971](https://github.com/stranske/Workflows/issues/1971)) ([f185e71](https://github.com/stranske/Workflows/commit/f185e71e4672169088c37a5a16132587045a21ba))
* align weekly metrics review contracts ([31af196](https://github.com/stranske/Workflows/commit/31af196c0530471372ed3ce6c5740caba0bf40fb))
* allow post ci summary path execution ([a03c6ff](https://github.com/stranske/Workflows/commit/a03c6ff48a237a1725df2f34ed0a44d978e70e41))
* allow post ci summary path execution ([5e0c177](https://github.com/stranske/Workflows/commit/5e0c177293ff5e0e67f28a8a96e34b512bd2952f))
* **app-baseline-kit:** ship PEP 561 py.typed marker ([#2204](https://github.com/stranske/Workflows/issues/2204)) ([13f9488](https://github.com/stranske/Workflows/commit/13f94883220bbfb0ca69a4666fb44a49e0ae8172))
* **autofix:** remove invalid workflow_job trigger from consumer template ([#2111](https://github.com/stranske/Workflows/issues/2111)) ([9c0b8fe](https://github.com/stranske/Workflows/commit/9c0b8fe56a3ae867ab8b704675ed1c6f4e683a56))
* avoid packaged test submodule masking ([29b5a38](https://github.com/stranske/Workflows/commit/29b5a38c8206e6de9b2f054744252ef885ad61c2))
* **backplane:** conformance gate skips on missing run envelope ([a16f3c4](https://github.com/stranske/Workflows/commit/a16f3c41e0ce8d22a42711c0dbf7a757599411db))
* bound coverage guard artifact discovery ([#2166](https://github.com/stranske/Workflows/issues/2166)) ([f264f8f](https://github.com/stranske/Workflows/commit/f264f8f4d2e56d46597f6eb9d404ff8153108476))
* bump claude code review action ([#2084](https://github.com/stranske/Workflows/issues/2084)) ([3365ea9](https://github.com/stranske/Workflows/commit/3365ea99cf254fdbe7ec244041a32209cbf42dd9))
* bump claude code review action ([#2147](https://github.com/stranske/Workflows/issues/2147)) ([8748c0b](https://github.com/stranske/Workflows/commit/8748c0b2c7e5854627469cc9073bae160c596fc7))
* bump Codex CLI for gpt-5.5 runs ([e84cd3d](https://github.com/stranske/Workflows/commit/e84cd3dbfc1af85333e6956c4b1f8186f0b7dafa))
* bump shared consumer workflow actions ([#2146](https://github.com/stranske/Workflows/issues/2146)) ([42b3291](https://github.com/stranske/Workflows/commit/42b3291c7a2f2d4b42c7e86116f319ca7d758170))
* bump shared llm dependency pins ([#2149](https://github.com/stranske/Workflows/issues/2149)) ([a450c06](https://github.com/stranske/Workflows/commit/a450c067ee36f630e3c12f45f932ea1cabea9cfc))
* bump synced Claude Code action pin ([#1970](https://github.com/stranske/Workflows/issues/1970)) ([05403e0](https://github.com/stranske/Workflows/commit/05403e0d20069547296171cad4951f8a9b815c1c))
* bump workflow llm anthropic pin ([#2061](https://github.com/stranske/Workflows/issues/2061)) ([7305a59](https://github.com/stranske/Workflows/commit/7305a59b70c54dc97b06bf328e5dd5a6a807e318))
* carry forward sync review followups ([#2117](https://github.com/stranske/Workflows/issues/2117)) ([aa5fca7](https://github.com/stranske/Workflows/commit/aa5fca74c8cf97d74d6847359c580925402f1080))
* cast ci triage llm clients ([#2439](https://github.com/stranske/Workflows/issues/2439)) ([0619452](https://github.com/stranske/Workflows/commit/061945267375b07e3af048440ee9bd1802a825d1))
* centralize checklist placeholder handling ([75c8462](https://github.com/stranske/Workflows/commit/75c8462e543d885f5a398a6d2e47d0767dd61018))
* clarify embedding provider import errors ([4f80749](https://github.com/stranske/Workflows/commit/4f80749627cee044886040427f6f0b1a6a1dbd8a))
* clear stale human blockers on keepalive success ([b01968e](https://github.com/stranske/Workflows/commit/b01968e878c83c83c949e894de5c64c0b4bfb48b))
* close remaining sync review debt ([#2065](https://github.com/stranske/Workflows/issues/2065)) ([bbb552d](https://github.com/stranske/Workflows/commit/bbb552da057ae61d4473d43c4e9305cbed1aabf2))
* collect priority weekly artifacts from producers ([#1946](https://github.com/stranske/Workflows/issues/1946)) ([559c763](https://github.com/stranske/Workflows/commit/559c76326138b8e3fc9720d212747bbe2556ea3f))
* complete metrics NDJSON parser consolidation ([7d1021d](https://github.com/stranske/Workflows/commit/7d1021db9485662bc1bec8db77a43a4229f7773a))
* consolidate 4 local _read_ndjson copies to canonical ndjson_parser ([#2340](https://github.com/stranske/Workflows/issues/2340)) ([c850cbf](https://github.com/stranske/Workflows/commit/c850cbf57ac1f2fa6808cc2ba54c0fa3823523d8))
* count LangSmith trace URL coverage ([#2124](https://github.com/stranske/Workflows/issues/2124)) ([a616da4](https://github.com/stranske/Workflows/commit/a616da4b1f32ae745f1fc2e12da7c7f4cabf5960))
* **cursor:** default cursor-agent to --model auto (stop gpt-5.5 Max API burn) ([#2381](https://github.com/stranske/Workflows/issues/2381)) ([4afc44f](https://github.com/stranske/Workflows/commit/4afc44f33f046597179d66097473897bc05d732f))
* **deps:** regenerate stale requirements.lock + reconcile pytest pin ([#2404](https://github.com/stranske/Workflows/issues/2404)) ([4e5f6fa](https://github.com/stranske/Workflows/commit/4e5f6fa38b5a6dc56656b5b1079d97229b549ad8))
* detect workflow sync feedback context ([#2032](https://github.com/stranske/Workflows/issues/2032)) ([8226332](https://github.com/stranske/Workflows/commit/8226332fd9e28145d7c2440ec3a464357a3901f4))
* dispose draft keepalive PRs ([42dcbe8](https://github.com/stranske/Workflows/commit/42dcbe8341656e395a224af981a22d19feb5f50f))
* dispose draft keepalive PRs ([7b0d88b](https://github.com/stranske/Workflows/commit/7b0d88bf8097cf85faf58f62ce3fc123a6f945b3))
* **docs:** register agents-keepalive-sweep.yml in workflow inventories + EXPECTED_NAMES ([#2286](https://github.com/stranske/Workflows/issues/2286)) ([c22c889](https://github.com/stranske/Workflows/commit/c22c889a637275fb101de7bceee332b0e2490100))
* drop placeholder checklist rows ([f6cea45](https://github.com/stranske/Workflows/commit/f6cea4550208687bf62561c35d186840f09b7e82))
* enforce Health 74 template drift guard ([#2358](https://github.com/stranske/Workflows/issues/2358)) ([88d7850](https://github.com/stranske/Workflows/commit/88d785032302e8cc663cd096f5bea47a85f403b7)), closes [#2344](https://github.com/stranske/Workflows/issues/2344)
* fall back to assembled claude prompt path ([#2067](https://github.com/stranske/Workflows/issues/2067)) ([84e7196](https://github.com/stranske/Workflows/commit/84e71963921e3e703f7e07fb90e991f7a3a6b205))
* finaliseSkip writes skip-count marker comment (issue [#2325](https://github.com/stranske/Workflows/issues/2325)) ([#2332](https://github.com/stranske/Workflows/issues/2332)) ([b5a326b](https://github.com/stranske/Workflows/commit/b5a326b0516f3c3b6b3773406208f2c5698143d9))
* group runtime dependency bumps ([7c07a3a](https://github.com/stranske/Workflows/commit/7c07a3ada881a542e10d94247013975f4889a854))
* group workflow llm dependency pins ([#2083](https://github.com/stranske/Workflows/issues/2083)) ([c6f2c49](https://github.com/stranske/Workflows/commit/c6f2c49d13a000bc69b9f7015ce80566cddc083b))
* **guard:** allow Wave 0 deprecated-workflow removals through Health 45 guard ([#2007](https://github.com/stranske/Workflows/issues/2007)) ([9a87e88](https://github.com/stranske/Workflows/commit/9a87e88315550c8f246817bb77e665f6d6c9d267))
* harden issue PR context marker decoding ([fd74ac9](https://github.com/stranske/Workflows/commit/fd74ac90fc51c23d4df0b7666622c6ac2688dbcb))
* harden pytest config discovery ([#2227](https://github.com/stranske/Workflows/issues/2227)) ([2a89714](https://github.com/stranske/Workflows/commit/2a89714b84903864def14a373de040147089c63d))
* harden pytest config pythonpath detection ([#2231](https://github.com/stranske/Workflows/issues/2231)) ([60ddb56](https://github.com/stranske/Workflows/commit/60ddb5615a7f1eabce1c5a52e3d0ee6df96ce1c3))
* harden sync review context storage ([3ec58b7](https://github.com/stranske/Workflows/commit/3ec58b79c2d54b0c3c13b9ba64ddc05fb541af17))
* harden sync review source fixes ([3156439](https://github.com/stranske/Workflows/commit/3156439a64571bde3e8a9ba655fb2b00b92a0849))
* harden synced dependency tooling ([08efd8a](https://github.com/stranske/Workflows/commit/08efd8ad97f9040a2db12c9167fda66648e30693))
* harden synced metrics parser ([5646eec](https://github.com/stranske/Workflows/commit/5646eec72d8a26c1bb053d602c977153c74cfadc))
* harden synced metrics parser ([4590511](https://github.com/stranske/Workflows/commit/459051114fd11b1a930ea04d0344e69dbad7f359))
* harden synced post-ci helpers ([#2433](https://github.com/stranske/Workflows/issues/2433)) ([adcfb62](https://github.com/stranske/Workflows/commit/adcfb6297a1243e1282eefc107e86fe2c3fe8a32))
* harden synced runner helpers ([#2044](https://github.com/stranske/Workflows/issues/2044)) ([2e359bb](https://github.com/stranske/Workflows/commit/2e359bbf806cd2871d608dc10475e3b2d2d81dcb))
* harden tracker matching and eligibility checkout ([#2121](https://github.com/stranske/Workflows/issues/2121)) ([40d5594](https://github.com/stranske/Workflows/commit/40d5594478a15aaa02c86d80d17ab5a243b0a7c6))
* **health-74:** re-baseline 7 stale template-drift allowlist entries ([#2397](https://github.com/stranske/Workflows/issues/2397)) ([f6378d5](https://github.com/stranske/Workflows/commit/f6378d53a36192ee1a17c9588be7c67a5b5df18c))
* ignore test helper modules in dependency sync ([#2221](https://github.com/stranske/Workflows/issues/2221)) ([221a83f](https://github.com/stranske/Workflows/commit/221a83f7799169d25da52aff4e26b1c82b103bd4))
* include manifest path in contract load errors ([#2218](https://github.com/stranske/Workflows/issues/2218)) ([0833781](https://github.com/stranske/Workflows/commit/083378150435ce77df939ce9d3a5274029084ccf))
* infer agent from branch before falling back to default ([91fda11](https://github.com/stranske/Workflows/commit/91fda1154140ed40fc5d195fe4c1e406e5263e72))
* **integration:** sync pytest template pin ([#2432](https://github.com/stranske/Workflows/issues/2432)) ([c9890a4](https://github.com/stranske/Workflows/commit/c9890a41ccd38bb89c0bdd3bf776c77d6f707d20))
* **issue-pr-context:** floor token estimate at chars/4 to honor budget on compressible inputs ([#2035](https://github.com/stranske/Workflows/issues/2035)) ([14712a7](https://github.com/stranske/Workflows/commit/14712a74486e8cc0325e7a818896dd75b32865ec))
* keep autofix pins out of template sync ([4a242d0](https://github.com/stranske/Workflows/commit/4a242d0dee51ed00e3a271e3441af475ffbb0597))
* keep dev tool sync pins exact ([#2438](https://github.com/stranske/Workflows/issues/2438)) ([2e6a216](https://github.com/stranske/Workflows/commit/2e6a216df056fddbea5fbb91171288137485fb4c))
* keep OpenAI embedding api key runtime-compatible ([d6671de](https://github.com/stranske/Workflows/commit/d6671de8acc0e2116ff750242503d71abeed5e5f))
* keep OpenAI embedding api key runtime-compatible ([ed2b6d1](https://github.com/stranske/Workflows/commit/ed2b6d12b00eb2ba419ca562744195e03132f44b))
* keep OpenAI embedding key typed ([dac84c9](https://github.com/stranske/Workflows/commit/dac84c9ea5fb5a3269de9ce10caa134d16f57886))
* keep packaged test helper detection ([f375fd1](https://github.com/stranske/Workflows/commit/f375fd1c92f6cb0569f4c793dd1885eb49e698f2))
* keep synced metrics script self-contained ([6456318](https://github.com/stranske/Workflows/commit/6456318693452d93e6e4be49edb4f82ba62e883a))
* keep synced metrics script self-contained ([ca668dd](https://github.com/stranske/Workflows/commit/ca668dd1d60b54742ef3a94edfa96b7ef857e648))
* keepalive no-checklist handling + state-fingerprint 401/403 fallback ([#2010](https://github.com/stranske/Workflows/issues/2010)) ([3e95db2](https://github.com/stranske/Workflows/commit/3e95db222c008dacb5eedb7f74d5c6c288bf494b))
* **keepalive:** bound completed run-cap lookback ([#2322](https://github.com/stranske/Workflows/issues/2322)) ([0af9af7](https://github.com/stranske/Workflows/commit/0af9af7babd27ce1c5e3664149f610b83f9e12f6))
* **keepalive:** honor dry-run for post-work mutations ([#2269](https://github.com/stranske/Workflows/issues/2269)) ([#2293](https://github.com/stranske/Workflows/issues/2293)) ([d82b31b](https://github.com/stranske/Workflows/commit/d82b31b2a72d33635fda5c9f456f2decd8c78dff))
* **keepalive:** normaliseConfig preserves verifier_agent / progress_review_threshold / complete_gate_failure_rounds ([#2329](https://github.com/stranske/Workflows/issues/2329)) ([72e7551](https://github.com/stranske/Workflows/commit/72e75514601b68e2e8c7105c987d31da8bc5db4c))
* **langsmith:** stop zero-signal dashboard churn ([#2273](https://github.com/stranske/Workflows/issues/2273)) ([f5fcb08](https://github.com/stranske/Workflows/commit/f5fcb088dbca9cadd5ac0292e8b1dcfc0fc10ee0))
* **maint-65:** add idempotent label docs sync tests ([#1992](https://github.com/stranske/Workflows/issues/1992)) ([d5fd721](https://github.com/stranske/Workflows/commit/d5fd721f4039f5c4222cf03167d6db358560a3cc))
* **maint-69:** open ops issue on sync failure ([#1977](https://github.com/stranske/Workflows/issues/1977)) ([256b29c](https://github.com/stranske/Workflows/commit/256b29ca07a2b8fd6f566f55097eabb674457f5b))
* **maint:** use published action versions in bootstrap workflow ([edf3125](https://github.com/stranske/Workflows/commit/edf3125455a1241f22f19042d43f2944144920f1))
* narrow workflow sync acceptance markers ([68841e0](https://github.com/stranske/Workflows/commit/68841e01bead5fe8d60e9fb4270b8865cb9def5f))
* narrow workflow sync acceptance markers ([01a009b](https://github.com/stranske/Workflows/commit/01a009b5d156fa17216d00d616909020fe69299e))
* pass OpenAI embeddings api key as SecretStr ([7761664](https://github.com/stranske/Workflows/commit/77616646727b5ff8a96e3ce74a8f19ecaff71502))
* pass OpenAI embeddings api key as SecretStr ([aa6f19a](https://github.com/stranske/Workflows/commit/aa6f19a0022e396aa2131cc4a78d77dcbfe320f6))
* pass OpenAI embeddings api key as string ([#2255](https://github.com/stranske/Workflows/issues/2255)) ([ee3ef5a](https://github.com/stranske/Workflows/commit/ee3ef5a07526baae974431e9fd40ad4a32895ed9))
* pass OpenAI embeddings api key correctly ([#2253](https://github.com/stranske/Workflows/issues/2253)) ([220e4d5](https://github.com/stranske/Workflows/commit/220e4d503270402f9ab647f40359b9ea770308d9))
* pass PR number to fingerprint persistence ([8daf535](https://github.com/stranske/Workflows/commit/8daf535b83dba502dfd0a290417f4856456bb536))
* pin reusable ci workflows checkout ref ([#2068](https://github.com/stranske/Workflows/issues/2068)) ([1495e2d](https://github.com/stranske/Workflows/commit/1495e2d71e292708d5b41da7cb6cec4f8f806ebd))
* prefer gpt-5.5 for chatgpt codex runs ([#2239](https://github.com/stranske/Workflows/issues/2239)) ([b88c06d](https://github.com/stranske/Workflows/commit/b88c06d19ecf49c441a01560aae61fe10a679b50))
* preserve label-only tracker matching ([#2120](https://github.com/stranske/Workflows/issues/2120)) ([f5e74e0](https://github.com/stranske/Workflows/commit/f5e74e0f1cdf95e8d237d12cdc63bbf53f1f6439))
* preserve metrics after partial parse errors ([44d51b7](https://github.com/stranske/Workflows/commit/44d51b72f58af2242821fae89108ea2c8d4d2d2c))
* preserve metrics after partial parse errors ([088fd4f](https://github.com/stranske/Workflows/commit/088fd4f8bd40479ac83452833a7442a4e4f30eb8))
* read pytest pythonpath configs ([#2226](https://github.com/stranske/Workflows/issues/2226)) ([1889240](https://github.com/stranske/Workflows/commit/18892408ec48b75a020f49435add3abec4be57c0))
* refine packaged test module detection ([#2225](https://github.com/stranske/Workflows/issues/2225)) ([d0a03fc](https://github.com/stranske/Workflows/commit/d0a03fccf2d7417ee2f6dd1179b0ad9cf42a39c1))
* refine test helper dependency detection ([#2222](https://github.com/stranske/Workflows/issues/2222)) ([edca117](https://github.com/stranske/Workflows/commit/edca1176fcce7cbb661e8b639c6f891863d460af))
* require coverage artifacts for coverage guard run ([#2164](https://github.com/stranske/Workflows/issues/2164)) ([c3f0074](https://github.com/stranske/Workflows/commit/c3f00747347439f9bc6f023734df6f8b7aa682c9))
* require tracker identity markers ([#2050](https://github.com/stranske/Workflows/issues/2050)) ([b68d433](https://github.com/stranske/Workflows/commit/b68d433a1f21a6bf420d98ccfad0c650606febb8))
* resolve pythonpath review debt ([#2232](https://github.com/stranske/Workflows/issues/2232)) ([b5491d8](https://github.com/stranske/Workflows/commit/b5491d83a1ef746a37e085ac8a6a80dc2ad62949))
* resolve remaining sync review debt ([6d24b9a](https://github.com/stranske/Workflows/commit/6d24b9a0fd855df3bcec9c55b9fbcd5e26fce02f))
* resolve reusable CI helper checkouts to the pinned ref ([#2346](https://github.com/stranske/Workflows/issues/2346)) ([901210f](https://github.com/stranske/Workflows/commit/901210fe0b09dec38d43c0756cc34c0dd1235330))
* resolve sync helper review debt ([610531f](https://github.com/stranske/Workflows/commit/610531f9d9f2892d22ae5b67df31d05ab3435e98))
* resolve sync helper review debt ([b683275](https://github.com/stranske/Workflows/commit/b683275a9a32a1b8253fc620f9ed3c7584532322))
* resolve sync review followup markers ([c2065bd](https://github.com/stranske/Workflows/commit/c2065bdf597d9e9c08e3cb59a15cd88db4686443))
* resolve sync tracker review debt ([e863c86](https://github.com/stranske/Workflows/commit/e863c860e6d4fffdf2863adf489ae914ad6e3306))
* resolve sync tracker review debt ([bb4d1b9](https://github.com/stranske/Workflows/commit/bb4d1b95248c758f62874494bc115639ed1c7ea8))
* resolve synced API client review debt ([#2250](https://github.com/stranske/Workflows/issues/2250)) ([47cc9bb](https://github.com/stranske/Workflows/commit/47cc9bbc8365faa6f0c7869fd64c1e69a6eda20d))
* resolve synced review debt ([#2248](https://github.com/stranske/Workflows/issues/2248)) ([28ef54c](https://github.com/stranske/Workflows/commit/28ef54ccfac96ef4899536d18eb5b76f6563b29f))
* resolve synced script type hygiene ([551f804](https://github.com/stranske/Workflows/commit/551f804fa083ed5003866b4a391ded2379d05835))
* resolve synced typecheck and gate summary failures ([c989974](https://github.com/stranske/Workflows/commit/c989974d7f676d3acbb6ccaf0e667afa6aca0184))
* resolve WORKFLOWS_STEWARD from env or module location in round2_runner ([#2331](https://github.com/stranske/Workflows/issues/2331)) ([6f80da4](https://github.com/stranske/Workflows/commit/6f80da4f87b9ff818b8fbaa86cce36dbba243058))
* retain langsmith fleet rollup artifact ([#2424](https://github.com/stranske/Workflows/issues/2424)) ([4744865](https://github.com/stranske/Workflows/commit/4744865dd6e59bcbaf6e43dd8e4ae8e9b1c136ce))
* route lock-held instructions to skip in keepalive worker gate ([#2330](https://github.com/stranske/Workflows/issues/2330)) ([af245c2](https://github.com/stranske/Workflows/commit/af245c261bf995439400564d4fccb0c4e97c9f3f))
* sanitize auto-pilot LangSmith env exports ([#2125](https://github.com/stranske/Workflows/issues/2125)) ([93a6c29](https://github.com/stranske/Workflows/commit/93a6c29c9fec486356cf5dd0a01db40177708efd))
* satisfy reusable ci scope mypy ([66e29b2](https://github.com/stranske/Workflows/commit/66e29b2a304168c228987840175c7df26ad0c45f))
* satisfy reusable ci scope mypy ([06166d9](https://github.com/stranske/Workflows/commit/06166d9c0dd483d037c66304a4c5c7abbfb97776))
* satisfy sync criterion ruff lint ([72e3bb4](https://github.com/stranske/Workflows/commit/72e3bb479439dbdbe8cd015608f74b24e07aad9e))
* satisfy sync criterion ruff lint ([ec518ad](https://github.com/stranske/Workflows/commit/ec518adbf5e29242eb50617bbd7c96fb83a1b30c))
* **security:** harden dependency bot actor checks ([#2429](https://github.com/stranske/Workflows/issues/2429)) ([5025c34](https://github.com/stranske/Workflows/commit/5025c34e7da551f266a462c6b644822d98c046e4))
* **selftest:** treat skipped zero-scenario runs as a clean pass ([#2307](https://github.com/stranske/Workflows/issues/2307)) ([a2c839a](https://github.com/stranske/Workflows/commit/a2c839aa3e3541272cb988485fe6a7c3c70d853b))
* simplify embedding provider model support ([#2252](https://github.com/stranske/Workflows/issues/2252)) ([476290c](https://github.com/stranske/Workflows/commit/476290c36aed3e2138298ba6fcb571368eeeac08))
* size round-2 subprocess timeout to full multi-turn budget ([#2334](https://github.com/stranske/Workflows/issues/2334)) ([8eb8a86](https://github.com/stranske/Workflows/commit/8eb8a86f78937299d69cc95504a1973c6f57d58f)), closes [#2326](https://github.com/stranske/Workflows/issues/2326)
* skip trip-planner vendored node modules sync ([#1969](https://github.com/stranske/Workflows/issues/1969)) ([809ee94](https://github.com/stranske/Workflows/commit/809ee94a1e15f0f65008fd6b2c838c22cb75559a))
* spawn agent in new session and use killpg to terminate process group ([#2333](https://github.com/stranske/Workflows/issues/2333)) ([6e7d3ab](https://github.com/stranske/Workflows/commit/6e7d3ab4465a0bdad12a9e46e10d4f43321fa108))
* sync gate summary helper to consumers ([#2427](https://github.com/stranske/Workflows/issues/2427)) ([dc55958](https://github.com/stranske/Workflows/commit/dc55958f8d7dd9eae35af202193df0d24be23eb0))
* sync integration dev tool pins ([#2436](https://github.com/stranske/Workflows/issues/2436)) ([f1babd5](https://github.com/stranske/Workflows/commit/f1babd519099c6705513b7b057b4fb72be45c013))
* sync reference pack helper to consumers ([d157bc1](https://github.com/stranske/Workflows/commit/d157bc1d800b30bf9b0da3d2927da1176342ed70))
* sync reference pack helper to consumers ([d2051ad](https://github.com/stranske/Workflows/commit/d2051ad8b2f401a0d313668e25d9ab3435611d26))
* **sync:** keep Template create-only workflows current ([a4968aa](https://github.com/stranske/Workflows/commit/a4968aaf2fff456b333f4874cd94e3f8b796ffa1))
* **sync:** manage docs/SETUP_CHECKLIST.md via the consumer sync manifest ([#2168](https://github.com/stranske/Workflows/issues/2168)) ([6c539be](https://github.com/stranske/Workflows/commit/6c539bea3232ae494d4d23f623a46ee5331965ad))
* **sync:** retire legacy consumer orchestrator ([#2163](https://github.com/stranske/Workflows/issues/2163)) ([08607f6](https://github.com/stranske/Workflows/commit/08607f6553ee4b376326c59385f0164b9c6f20f1))
* **templates:** add error_classifier.js to sparse-checkout in 5 consumer workflows ([#2398](https://github.com/stranske/Workflows/issues/2398)) ([07e521b](https://github.com/stranske/Workflows/commit/07e521b5044e75c746fbee37c8fc354ff083ecaf))
* **template:** unblock consumer-repo bootstrap (default_workflow_permissions, ci.yml pull_request trigger, guard allowlist) ([#2157](https://github.com/stranske/Workflows/issues/2157)) ([fe0dbbb](https://github.com/stranske/Workflows/commit/fe0dbbbbb2378c1f1cf22640d24ede4531ee84f7))
* type ci triage llm client ([#2437](https://github.com/stranske/Workflows/issues/2437)) ([7267107](https://github.com/stranske/Workflows/commit/726710701c872f70fb6d5325816e7ec862089097))
* unblock app baseline kit typecheck ([#2215](https://github.com/stranske/Workflows/issues/2215)) ([b902b42](https://github.com/stranske/Workflows/commit/b902b42fb1c8f19fcd1312115f23807508bc90f5))
* unblock dev version sync freshness reporting ([#1974](https://github.com/stranske/Workflows/issues/1974)) ([f9dbb10](https://github.com/stranske/Workflows/commit/f9dbb105cb3a639f83224500489fb7eb93155a2c))
* unblock renovate workflow updates ([#2426](https://github.com/stranske/Workflows/issues/2426)) ([dc781a8](https://github.com/stranske/Workflows/commit/dc781a85f1c12baa089f264e7fb25ea06b690857))
* unblock sync template gate failures ([#2217](https://github.com/stranske/Workflows/issues/2217)) ([6c97b27](https://github.com/stranske/Workflows/commit/6c97b27fb653923bd430cdd0f35ffdc27d00d95f))
* use canonical setup checklist maintenance link ([#2216](https://github.com/stranske/Workflows/issues/2216)) ([e2f4fde](https://github.com/stranske/Workflows/commit/e2f4fde21ac787772c8e9f4f8e551498bc543ade))
* use local eligibility action in workflows ([#2116](https://github.com/stranske/Workflows/issues/2116)) ([c5924e6](https://github.com/stranske/Workflows/commit/c5924e6ede6ca3e151e5d24dd09bd3986d9d0483))
* **verifier:** floor verdict at CONCERNS when CI failed on merge commit ([#2271](https://github.com/stranske/Workflows/issues/2271)) ([ec5fd58](https://github.com/stranske/Workflows/commit/ec5fd5862013c03c29f16e36d91bee45807f690a))
* **verifier:** include retry classifier in sparse checkouts ([c5ae1f5](https://github.com/stranske/Workflows/commit/c5ae1f5f7370504f74ee475b197117cb1824c739))
* **verifier:** pass checked PR number to reusable run ([e44246e](https://github.com/stranske/Workflows/commit/e44246ec1cdcfdccaf8c5e28ef7f42b87dce0ad4))
* **workflows:** error_classifier.js in root sparse-checkouts (+ green up the two pre-existing CI failures) ([#2402](https://github.com/stranske/Workflows/issues/2402)) ([494a262](https://github.com/stranske/Workflows/commit/494a2620485b7c18b3b77be62e329bb8504825d6))

## [1.9.0](https://github.com/stranske/Workflows/compare/v1.8.0...v1.9.0) (2026-06-18)


### Features

* **#2336:** add agent-stub garbage collector (prune_agent_stubs.py + maint-84) ([#2339](https://github.com/stranske/Workflows/issues/2339)) ([e43b361](https://github.com/stranske/Workflows/commit/e43b36147923303e27daca30d13ff2f8a0dbf8a4))
* add agent-event-eligibility composite action ([8c7c215](https://github.com/stranske/Workflows/commit/8c7c215cc2a88605684e357d7a53443dc07dcb3a))
* add artifact-cache composite action ([154d5a2](https://github.com/stranske/Workflows/commit/154d5a2e45a4d5428f4545d448a0d7a23a25e1fe))
* add deterministic docs-drift detector (scripts/check_docs_drift.py) ([#2416](https://github.com/stranske/Workflows/issues/2416)) ([c38cdd6](https://github.com/stranske/Workflows/commit/c38cdd6a0b27c60c9adf3d6ea3d2640084048d59))
* add issue-pr-context-assembly helper with token budget caps ([b0a0bc9](https://github.com/stranske/Workflows/commit/b0a0bc9eb5665d3013640157ccdd435eaf73e7bb))
* add path-classifier action ([#2000](https://github.com/stranske/Workflows/issues/2000)) ([c914b9a](https://github.com/stranske/Workflows/commit/c914b9ae05583862a9dcfad5982b4a754889852d))
* add release-please for automated releases ([#2408](https://github.com/stranske/Workflows/issues/2408)) ([4e380d1](https://github.com/stranske/Workflows/commit/4e380d18ed1825156ed6a308a5de3547f3ea47f2))
* add reusable-ci-scope helper for changed-input scenario selection ([6f8c388](https://github.com/stranske/Workflows/commit/6f8c388ef96a8275e101ac71d220dedcb10fe740))
* add Semgrep CE security scan (health-52-semgrep.yml) ([#2375](https://github.com/stranske/Workflows/issues/2375)) ([165f019](https://github.com/stranske/Workflows/commit/165f019bcc2bb4855dac00a7b39681ea3517f6c3))
* add shared runner library for prompt assembly + dispatch debounce ([#2024](https://github.com/stranske/Workflows/issues/2024)) ([cd18b3e](https://github.com/stranske/Workflows/commit/cd18b3e761d6483ec96a1d05a17b4712e5bb0ae3))
* add shared verifier config module ([#2038](https://github.com/stranske/Workflows/issues/2038)) ([7952540](https://github.com/stranske/Workflows/commit/7952540763fe342531e91b73eec1aea25eb28cde))
* add state-fingerprint shared helper for unchanged-state skip ([#1998](https://github.com/stranske/Workflows/issues/1998)) ([ac4b539](https://github.com/stranske/Workflows/commit/ac4b539c324c54ee8b53b0b57be389ee700413da))
* add sync-tracker-state shared library ([7e0c7ee](https://github.com/stranske/Workflows/commit/7e0c7eea16fe30b52124d75c86402616f747e242))
* add sync-tracker-state shared library ([89af857](https://github.com/stranske/Workflows/commit/89af8579f88c3ff7522780eb0ac85caf15d6f8d8))
* **agents:** add Cursor as a keepalive coding agent ([#2317](https://github.com/stranske/Workflows/issues/2317)) ([c505126](https://github.com/stranske/Workflows/commit/c50512601f8511951f2f8cb6549f8f33c94ec3b1))
* **agents:** add Gemini as a keepalive coding agent ([37aa314](https://github.com/stranske/Workflows/commit/37aa31432df0343c898056177c1d0be719ea4046))
* **agents:** wire agent:cursor into the autofix loop (Phase 1b) ([#2321](https://github.com/stranske/Workflows/issues/2321)) ([dbd9985](https://github.com/stranske/Workflows/commit/dbd998579752c0e06f4a429c418969c25430543e))
* **baseline-kit:** JSON/API response snapshot helper (api-snapshot modality) ([#2207](https://github.com/stranske/Workflows/issues/2207)) ([ea8ab51](https://github.com/stranske/Workflows/commit/ea8ab51fe05adb11087c29d0c669814ee50c39c9))
* **ci:** add maint-48 monthly docs-drift audit (seeds a scoped lane-actionable issue) ([#2367](https://github.com/stranske/Workflows/issues/2367)) ([d802198](https://github.com/stranske/Workflows/commit/d802198778bbfecf87904dbf1b4f079cf535959c))
* **ci:** add OpenSSF Scorecard report-only workflow ([#2376](https://github.com/stranske/Workflows/issues/2376)) ([#2377](https://github.com/stranske/Workflows/issues/2377)) ([d901069](https://github.com/stranske/Workflows/commit/d901069f322190b50a2b13540f539baadb267dc2))
* **ci:** add reusable cross-repo smoke workflow ([#2378](https://github.com/stranske/Workflows/issues/2378)) ([036af6c](https://github.com/stranske/Workflows/commit/036af6c05ac4d2f70e87bbd55c3cbaf2e8720220))
* extract auto-pilot transition logic ([#2051](https://github.com/stranske/Workflows/issues/2051)) ([a7bea98](https://github.com/stranske/Workflows/commit/a7bea98803b51d5354f6aac1111c71c5c0373ec7))
* **keepalive:** enforce pause/needs-human guardrails in the loop + level-based sweep ([#2267](https://github.com/stranske/Workflows/issues/2267)) ([#2283](https://github.com/stranske/Workflows/issues/2283)) ([b27df78](https://github.com/stranske/Workflows/commit/b27df78d2b5f28b833f1feefacd91a49d6d5ffeb))
* **maint:** automate fresh-consumer bootstrap GitHub-settings toggles ([#2170](https://github.com/stranske/Workflows/issues/2170)) ([#2171](https://github.com/stranske/Workflows/issues/2171)) ([31cd968](https://github.com/stranske/Workflows/commit/31cd968f3afaf9dc5d72de35afc59ce5b5fff36f))
* register stranske/learning-management-system as first-party consumer ([#2156](https://github.com/stranske/Workflows/issues/2156)) ([a0354c3](https://github.com/stranske/Workflows/commit/a0354c32b35a7c8650a0c5a68cd6775560a794d5))
* **repo-review:** cycle-bind blanket approvals (stale-feedback guard) ([#2272](https://github.com/stranske/Workflows/issues/2272) core) ([#2285](https://github.com/stranske/Workflows/issues/2285)) ([d2488e5](https://github.com/stranske/Workflows/commit/d2488e56fd4cb6838155c05453c6892d300f528b))
* **test:** add bot comment handler fixture coverage ([#2047](https://github.com/stranske/Workflows/issues/2047)) ([9bea92b](https://github.com/stranske/Workflows/commit/9bea92b2a0820719f459e751a448736a1e264704))
* **test:** add contract fixtures for reusable-10-ci-python inputs and artifacts ([#2055](https://github.com/stranske/Workflows/issues/2055)) ([63dc635](https://github.com/stranske/Workflows/commit/63dc635bdd6f9efdcfa44b7f790838004157119b))
* **test:** add fixture coverage for maint-50 tool-version parsing ([#2054](https://github.com/stranske/Workflows/issues/2054)) ([7364038](https://github.com/stranske/Workflows/commit/7364038c84ca597d9d0c8d068e926ba77bc651fd))
* **test:** add issue intake import fixtures ([#2053](https://github.com/stranske/Workflows/issues/2053)) ([6f96675](https://github.com/stranske/Workflows/commit/6f966752317b523305d36dbc3422353852cbef78))
* validate agent registry capacity blocks ([#2353](https://github.com/stranske/Workflows/issues/2353)) ([7d01d66](https://github.com/stranske/Workflows/commit/7d01d669128891cc3257da98e0098752b8a3dd80))
* wire agent-event-eligibility into 8 event-no-op-gate workflows ([#2003](https://github.com/stranske/Workflows/issues/2003)) ([6132c28](https://github.com/stranske/Workflows/commit/6132c28b6a9daef62e4a36f5abda716b1be67b48))
* wire artifact-cache into workflows ([#2042](https://github.com/stranske/Workflows/issues/2042)) ([ba538b0](https://github.com/stranske/Workflows/commit/ba538b0ef3c6f5a323c2fc8ff1ce633b1de25a71))
* wire issue-pr-context-assembly into 5 workflows ([#2026](https://github.com/stranske/Workflows/issues/2026)) ([fdb4c0f](https://github.com/stranske/Workflows/commit/fdb4c0f7ba1b54b7965212c3d27796a8bd640e99))
* wire path-classifier into 4 first-party CI gate workflows (Workflows-side) ([#2001](https://github.com/stranske/Workflows/issues/2001)) ([0e0674d](https://github.com/stranske/Workflows/commit/0e0674d28914e6aab3b434619a8a1d9eecdce149))
* wire reusable-ci-scope into 4 reusable-CI workflows ([#2043](https://github.com/stranske/Workflows/issues/2043)) ([c5c29ac](https://github.com/stranske/Workflows/commit/c5c29acf03a96b7f81ed5919b5d646d33f52e929))
* wire runner library into workflows ([#2027](https://github.com/stranske/Workflows/issues/2027)) ([f12a97b](https://github.com/stranske/Workflows/commit/f12a97b1bbbe684b20eb07c892100b63ce4e38b0))
* wire shared verifier config ([#2041](https://github.com/stranske/Workflows/issues/2041)) ([6bfb733](https://github.com/stranske/Workflows/commit/6bfb733d277a8132c5f1b2b98a77740c2906400e))
* wire state-fingerprint into 6 unchanged-state-skip workflows ([#2002](https://github.com/stranske/Workflows/issues/2002)) ([98f18b8](https://github.com/stranske/Workflows/commit/98f18b8cb57e94ee34ed9a00344a1e3d8a02abd2))
* wire sync-tracker-state library into sync workflows ([#2025](https://github.com/stranske/Workflows/issues/2025)) ([129cfc0](https://github.com/stranske/Workflows/commit/129cfc00ee80ee14ca0860e7fe1a573435653ebc))


### Bug Fixes

* add artifact cache consumer template ([f870067](https://github.com/stranske/Workflows/commit/f87006724d2e6f588038d315f4d3ea23bf00c16d))
* add artifact cache consumer template ([ada487e](https://github.com/stranske/Workflows/commit/ada487ed1410dc7a0fcb395186504cf08971880b))
* address Collab Admin sync review blockers ([8ac4b6f](https://github.com/stranske/Workflows/commit/8ac4b6f73d03ff7d98bd126c20e52e574c38a946))
* address consumer sync review feedback ([9c68799](https://github.com/stranske/Workflows/commit/9c687996e48384e41529dbffb25ac37d0d14f63c))
* address current sync review blockers ([d9a92a4](https://github.com/stranske/Workflows/commit/d9a92a4ff0545eff99b7bf7aada93c6cfbbfaea6))
* address current sync review blockers ([38d53d3](https://github.com/stranske/Workflows/commit/38d53d35018cab2c6352ce5910ec0d2514b45f55))
* address final sync review debt ([#2069](https://github.com/stranske/Workflows/issues/2069)) ([b944e1c](https://github.com/stranske/Workflows/commit/b944e1c6ae70e10fbc612d543957e524b09785fc))
* address refreshed sync review blockers ([#1945](https://github.com/stranske/Workflows/issues/1945)) ([f896bcb](https://github.com/stranske/Workflows/commit/f896bcbf71356eb95128062f53c1a8ccd7bae9d5))
* address replacement sync review blockers ([#2060](https://github.com/stranske/Workflows/issues/2060)) ([e09cfbb](https://github.com/stranske/Workflows/commit/e09cfbb411eabab32448e148ba491675d40e0f22))
* address replacement sync review debt ([3990dcb](https://github.com/stranske/Workflows/commit/3990dcbc47af3ddf1528d69373776744e8cf880c))
* address replacement sync review debt ([12c598a](https://github.com/stranske/Workflows/commit/12c598ad5be15b7e08da0eb44182978e8d0cf87a))
* address sync helper review debt ([50ad3bc](https://github.com/stranske/Workflows/commit/50ad3bca0d53b081e743f2603444ed2888d692e6))
* address sync helper review debt ([45e0058](https://github.com/stranske/Workflows/commit/45e00580ea8e59626e59dea71b0a41bb84959512))
* address sync review automation debt ([#2062](https://github.com/stranske/Workflows/issues/2062)) ([1339094](https://github.com/stranske/Workflows/commit/1339094087e2552adb4be8fc19391a65f6a6dc25))
* address sync review blockers ([#2058](https://github.com/stranske/Workflows/issues/2058)) ([2f3ae1d](https://github.com/stranske/Workflows/commit/2f3ae1dfdacf716ca9d39be9cc05160190765bf0))
* address sync review blockers ([#2059](https://github.com/stranske/Workflows/issues/2059)) ([8b12c11](https://github.com/stranske/Workflows/commit/8b12c11376e4c87f0f3def88c8b34c302d5c4b5a))
* address sync review feedback ([a3b2043](https://github.com/stranske/Workflows/commit/a3b2043b02fb08f2c1dc60f62ff168ea2509cf5e))
* address sync review feedback ([c8253fb](https://github.com/stranske/Workflows/commit/c8253fbc3e10f8a3a74e1b79dce7dd05b54caf80))
* address sync review feedback ([b975c90](https://github.com/stranske/Workflows/commit/b975c900bcb4fa40d9ab04ad6cf78485f7933469))
* address sync review follow-ups ([#2119](https://github.com/stranske/Workflows/issues/2119)) ([f3098b7](https://github.com/stranske/Workflows/commit/f3098b759f619007b4850f52956ef7525273f651))
* address sync review followups ([#2063](https://github.com/stranske/Workflows/issues/2063)) ([be246c1](https://github.com/stranske/Workflows/commit/be246c17ba7041107c4a0fc5c4cf6e6ccaf46505))
* address sync review helper feedback ([#2040](https://github.com/stranske/Workflows/issues/2040)) ([5f2cdce](https://github.com/stranske/Workflows/commit/5f2cdcefbc90142e95a564351f84900315915214))
* address sync review rerun blockers ([598469d](https://github.com/stranske/Workflows/commit/598469d200e8498c131c169d7d319abeaa2c4036))
* address sync review rerun blockers ([186176a](https://github.com/stranske/Workflows/commit/186176ae9398873d41e1bc1781aade98b93ccfbc))
* address sync review source blockers ([#1940](https://github.com/stranske/Workflows/issues/1940)) ([3546ba5](https://github.com/stranske/Workflows/commit/3546ba58036e097e10202e05d49ac20ca6d860d5))
* address sync review source context regressions ([#1957](https://github.com/stranske/Workflows/issues/1957)) ([aae9aaf](https://github.com/stranske/Workflows/commit/aae9aaf0f5abb9041cdf29cd628d89bc53addd73))
* address sync source review blockers ([#1941](https://github.com/stranske/Workflows/issues/1941)) ([e8b35a3](https://github.com/stranske/Workflows/commit/e8b35a3c9216220c2f00dd01de6803798c9785f8))
* align autofix tool pin ownership ([#1971](https://github.com/stranske/Workflows/issues/1971)) ([f185e71](https://github.com/stranske/Workflows/commit/f185e71e4672169088c37a5a16132587045a21ba))
* align weekly metrics review contracts ([31af196](https://github.com/stranske/Workflows/commit/31af196c0530471372ed3ce6c5740caba0bf40fb))
* allow post ci summary path execution ([a03c6ff](https://github.com/stranske/Workflows/commit/a03c6ff48a237a1725df2f34ed0a44d978e70e41))
* allow post ci summary path execution ([5e0c177](https://github.com/stranske/Workflows/commit/5e0c177293ff5e0e67f28a8a96e34b512bd2952f))
* **app-baseline-kit:** ship PEP 561 py.typed marker ([#2204](https://github.com/stranske/Workflows/issues/2204)) ([13f9488](https://github.com/stranske/Workflows/commit/13f94883220bbfb0ca69a4666fb44a49e0ae8172))
* **autofix:** remove invalid workflow_job trigger from consumer template ([#2111](https://github.com/stranske/Workflows/issues/2111)) ([9c0b8fe](https://github.com/stranske/Workflows/commit/9c0b8fe56a3ae867ab8b704675ed1c6f4e683a56))
* avoid packaged test submodule masking ([29b5a38](https://github.com/stranske/Workflows/commit/29b5a38c8206e6de9b2f054744252ef885ad61c2))
* **backplane:** conformance gate skips on missing run envelope ([a16f3c4](https://github.com/stranske/Workflows/commit/a16f3c41e0ce8d22a42711c0dbf7a757599411db))
* bound coverage guard artifact discovery ([#2166](https://github.com/stranske/Workflows/issues/2166)) ([f264f8f](https://github.com/stranske/Workflows/commit/f264f8f4d2e56d46597f6eb9d404ff8153108476))
* bump claude code review action ([#2084](https://github.com/stranske/Workflows/issues/2084)) ([3365ea9](https://github.com/stranske/Workflows/commit/3365ea99cf254fdbe7ec244041a32209cbf42dd9))
* bump claude code review action ([#2147](https://github.com/stranske/Workflows/issues/2147)) ([8748c0b](https://github.com/stranske/Workflows/commit/8748c0b2c7e5854627469cc9073bae160c596fc7))
* bump Codex CLI for gpt-5.5 runs ([e84cd3d](https://github.com/stranske/Workflows/commit/e84cd3dbfc1af85333e6956c4b1f8186f0b7dafa))
* bump shared consumer workflow actions ([#2146](https://github.com/stranske/Workflows/issues/2146)) ([42b3291](https://github.com/stranske/Workflows/commit/42b3291c7a2f2d4b42c7e86116f319ca7d758170))
* bump shared llm dependency pins ([#2149](https://github.com/stranske/Workflows/issues/2149)) ([a450c06](https://github.com/stranske/Workflows/commit/a450c067ee36f630e3c12f45f932ea1cabea9cfc))
* bump synced Claude Code action pin ([#1970](https://github.com/stranske/Workflows/issues/1970)) ([05403e0](https://github.com/stranske/Workflows/commit/05403e0d20069547296171cad4951f8a9b815c1c))
* bump workflow llm anthropic pin ([#2061](https://github.com/stranske/Workflows/issues/2061)) ([7305a59](https://github.com/stranske/Workflows/commit/7305a59b70c54dc97b06bf328e5dd5a6a807e318))
* carry forward sync review followups ([#2117](https://github.com/stranske/Workflows/issues/2117)) ([aa5fca7](https://github.com/stranske/Workflows/commit/aa5fca74c8cf97d74d6847359c580925402f1080))
* cast ci triage llm clients ([#2439](https://github.com/stranske/Workflows/issues/2439)) ([0619452](https://github.com/stranske/Workflows/commit/061945267375b07e3af048440ee9bd1802a825d1))
* centralize checklist placeholder handling ([75c8462](https://github.com/stranske/Workflows/commit/75c8462e543d885f5a398a6d2e47d0767dd61018))
* clarify embedding provider import errors ([4f80749](https://github.com/stranske/Workflows/commit/4f80749627cee044886040427f6f0b1a6a1dbd8a))
* clear stale human blockers on keepalive success ([b01968e](https://github.com/stranske/Workflows/commit/b01968e878c83c83c949e894de5c64c0b4bfb48b))
* close remaining sync review debt ([#2065](https://github.com/stranske/Workflows/issues/2065)) ([bbb552d](https://github.com/stranske/Workflows/commit/bbb552da057ae61d4473d43c4e9305cbed1aabf2))
* collect priority weekly artifacts from producers ([#1946](https://github.com/stranske/Workflows/issues/1946)) ([559c763](https://github.com/stranske/Workflows/commit/559c76326138b8e3fc9720d212747bbe2556ea3f))
* complete metrics NDJSON parser consolidation ([7d1021d](https://github.com/stranske/Workflows/commit/7d1021db9485662bc1bec8db77a43a4229f7773a))
* consolidate 4 local _read_ndjson copies to canonical ndjson_parser ([#2340](https://github.com/stranske/Workflows/issues/2340)) ([c850cbf](https://github.com/stranske/Workflows/commit/c850cbf57ac1f2fa6808cc2ba54c0fa3823523d8))
* count LangSmith trace URL coverage ([#2124](https://github.com/stranske/Workflows/issues/2124)) ([a616da4](https://github.com/stranske/Workflows/commit/a616da4b1f32ae745f1fc2e12da7c7f4cabf5960))
* **cursor:** default cursor-agent to --model auto (stop gpt-5.5 Max API burn) ([#2381](https://github.com/stranske/Workflows/issues/2381)) ([4afc44f](https://github.com/stranske/Workflows/commit/4afc44f33f046597179d66097473897bc05d732f))
* **deps:** regenerate stale requirements.lock + reconcile pytest pin ([#2404](https://github.com/stranske/Workflows/issues/2404)) ([4e5f6fa](https://github.com/stranske/Workflows/commit/4e5f6fa38b5a6dc56656b5b1079d97229b549ad8))
* detect workflow sync feedback context ([#2032](https://github.com/stranske/Workflows/issues/2032)) ([8226332](https://github.com/stranske/Workflows/commit/8226332fd9e28145d7c2440ec3a464357a3901f4))
* dispose draft keepalive PRs ([42dcbe8](https://github.com/stranske/Workflows/commit/42dcbe8341656e395a224af981a22d19feb5f50f))
* dispose draft keepalive PRs ([7b0d88b](https://github.com/stranske/Workflows/commit/7b0d88bf8097cf85faf58f62ce3fc123a6f945b3))
* **docs:** register agents-keepalive-sweep.yml in workflow inventories + EXPECTED_NAMES ([#2286](https://github.com/stranske/Workflows/issues/2286)) ([c22c889](https://github.com/stranske/Workflows/commit/c22c889a637275fb101de7bceee332b0e2490100))
* drop placeholder checklist rows ([f6cea45](https://github.com/stranske/Workflows/commit/f6cea4550208687bf62561c35d186840f09b7e82))
* enforce Health 74 template drift guard ([#2358](https://github.com/stranske/Workflows/issues/2358)) ([88d7850](https://github.com/stranske/Workflows/commit/88d785032302e8cc663cd096f5bea47a85f403b7)), closes [#2344](https://github.com/stranske/Workflows/issues/2344)
* fall back to assembled claude prompt path ([#2067](https://github.com/stranske/Workflows/issues/2067)) ([84e7196](https://github.com/stranske/Workflows/commit/84e71963921e3e703f7e07fb90e991f7a3a6b205))
* finaliseSkip writes skip-count marker comment (issue [#2325](https://github.com/stranske/Workflows/issues/2325)) ([#2332](https://github.com/stranske/Workflows/issues/2332)) ([b5a326b](https://github.com/stranske/Workflows/commit/b5a326b0516f3c3b6b3773406208f2c5698143d9))
* group runtime dependency bumps ([7c07a3a](https://github.com/stranske/Workflows/commit/7c07a3ada881a542e10d94247013975f4889a854))
* group workflow llm dependency pins ([#2083](https://github.com/stranske/Workflows/issues/2083)) ([c6f2c49](https://github.com/stranske/Workflows/commit/c6f2c49d13a000bc69b9f7015ce80566cddc083b))
* **guard:** allow Wave 0 deprecated-workflow removals through Health 45 guard ([#2007](https://github.com/stranske/Workflows/issues/2007)) ([9a87e88](https://github.com/stranske/Workflows/commit/9a87e88315550c8f246817bb77e665f6d6c9d267))
* harden issue PR context marker decoding ([fd74ac9](https://github.com/stranske/Workflows/commit/fd74ac90fc51c23d4df0b7666622c6ac2688dbcb))
* harden pytest config discovery ([#2227](https://github.com/stranske/Workflows/issues/2227)) ([2a89714](https://github.com/stranske/Workflows/commit/2a89714b84903864def14a373de040147089c63d))
* harden pytest config pythonpath detection ([#2231](https://github.com/stranske/Workflows/issues/2231)) ([60ddb56](https://github.com/stranske/Workflows/commit/60ddb5615a7f1eabce1c5a52e3d0ee6df96ce1c3))
* harden sync review context storage ([3ec58b7](https://github.com/stranske/Workflows/commit/3ec58b79c2d54b0c3c13b9ba64ddc05fb541af17))
* harden sync review source fixes ([3156439](https://github.com/stranske/Workflows/commit/3156439a64571bde3e8a9ba655fb2b00b92a0849))
* harden synced dependency tooling ([08efd8a](https://github.com/stranske/Workflows/commit/08efd8ad97f9040a2db12c9167fda66648e30693))
* harden synced metrics parser ([5646eec](https://github.com/stranske/Workflows/commit/5646eec72d8a26c1bb053d602c977153c74cfadc))
* harden synced metrics parser ([4590511](https://github.com/stranske/Workflows/commit/459051114fd11b1a930ea04d0344e69dbad7f359))
* harden synced post-ci helpers ([#2433](https://github.com/stranske/Workflows/issues/2433)) ([adcfb62](https://github.com/stranske/Workflows/commit/adcfb6297a1243e1282eefc107e86fe2c3fe8a32))
* harden synced runner helpers ([#2044](https://github.com/stranske/Workflows/issues/2044)) ([2e359bb](https://github.com/stranske/Workflows/commit/2e359bbf806cd2871d608dc10475e3b2d2d81dcb))
* harden tracker matching and eligibility checkout ([#2121](https://github.com/stranske/Workflows/issues/2121)) ([40d5594](https://github.com/stranske/Workflows/commit/40d5594478a15aaa02c86d80d17ab5a243b0a7c6))
* **health-74:** re-baseline 7 stale template-drift allowlist entries ([#2397](https://github.com/stranske/Workflows/issues/2397)) ([f6378d5](https://github.com/stranske/Workflows/commit/f6378d53a36192ee1a17c9588be7c67a5b5df18c))
* ignore test helper modules in dependency sync ([#2221](https://github.com/stranske/Workflows/issues/2221)) ([221a83f](https://github.com/stranske/Workflows/commit/221a83f7799169d25da52aff4e26b1c82b103bd4))
* include manifest path in contract load errors ([#2218](https://github.com/stranske/Workflows/issues/2218)) ([0833781](https://github.com/stranske/Workflows/commit/083378150435ce77df939ce9d3a5274029084ccf))
* infer agent from branch before falling back to default ([91fda11](https://github.com/stranske/Workflows/commit/91fda1154140ed40fc5d195fe4c1e406e5263e72))
* **integration:** sync pytest template pin ([#2432](https://github.com/stranske/Workflows/issues/2432)) ([c9890a4](https://github.com/stranske/Workflows/commit/c9890a41ccd38bb89c0bdd3bf776c77d6f707d20))
* **issue-pr-context:** floor token estimate at chars/4 to honor budget on compressible inputs ([#2035](https://github.com/stranske/Workflows/issues/2035)) ([14712a7](https://github.com/stranske/Workflows/commit/14712a74486e8cc0325e7a818896dd75b32865ec))
* keep autofix pins out of template sync ([4a242d0](https://github.com/stranske/Workflows/commit/4a242d0dee51ed00e3a271e3441af475ffbb0597))
* keep dev tool sync pins exact ([#2438](https://github.com/stranske/Workflows/issues/2438)) ([2e6a216](https://github.com/stranske/Workflows/commit/2e6a216df056fddbea5fbb91171288137485fb4c))
* keep OpenAI embedding api key runtime-compatible ([d6671de](https://github.com/stranske/Workflows/commit/d6671de8acc0e2116ff750242503d71abeed5e5f))
* keep OpenAI embedding api key runtime-compatible ([ed2b6d1](https://github.com/stranske/Workflows/commit/ed2b6d12b00eb2ba419ca562744195e03132f44b))
* keep OpenAI embedding key typed ([dac84c9](https://github.com/stranske/Workflows/commit/dac84c9ea5fb5a3269de9ce10caa134d16f57886))
* keep packaged test helper detection ([f375fd1](https://github.com/stranske/Workflows/commit/f375fd1c92f6cb0569f4c793dd1885eb49e698f2))
* keep synced metrics script self-contained ([6456318](https://github.com/stranske/Workflows/commit/6456318693452d93e6e4be49edb4f82ba62e883a))
* keep synced metrics script self-contained ([ca668dd](https://github.com/stranske/Workflows/commit/ca668dd1d60b54742ef3a94edfa96b7ef857e648))
* keepalive no-checklist handling + state-fingerprint 401/403 fallback ([#2010](https://github.com/stranske/Workflows/issues/2010)) ([3e95db2](https://github.com/stranske/Workflows/commit/3e95db222c008dacb5eedb7f74d5c6c288bf494b))
* **keepalive:** bound completed run-cap lookback ([#2322](https://github.com/stranske/Workflows/issues/2322)) ([0af9af7](https://github.com/stranske/Workflows/commit/0af9af7babd27ce1c5e3664149f610b83f9e12f6))
* **keepalive:** honor dry-run for post-work mutations ([#2269](https://github.com/stranske/Workflows/issues/2269)) ([#2293](https://github.com/stranske/Workflows/issues/2293)) ([d82b31b](https://github.com/stranske/Workflows/commit/d82b31b2a72d33635fda5c9f456f2decd8c78dff))
* **keepalive:** normaliseConfig preserves verifier_agent / progress_review_threshold / complete_gate_failure_rounds ([#2329](https://github.com/stranske/Workflows/issues/2329)) ([72e7551](https://github.com/stranske/Workflows/commit/72e75514601b68e2e8c7105c987d31da8bc5db4c))
* **langsmith:** stop zero-signal dashboard churn ([#2273](https://github.com/stranske/Workflows/issues/2273)) ([f5fcb08](https://github.com/stranske/Workflows/commit/f5fcb088dbca9cadd5ac0292e8b1dcfc0fc10ee0))
* **maint-65:** add idempotent label docs sync tests ([#1992](https://github.com/stranske/Workflows/issues/1992)) ([d5fd721](https://github.com/stranske/Workflows/commit/d5fd721f4039f5c4222cf03167d6db358560a3cc))
* **maint-69:** open ops issue on sync failure ([#1977](https://github.com/stranske/Workflows/issues/1977)) ([256b29c](https://github.com/stranske/Workflows/commit/256b29ca07a2b8fd6f566f55097eabb674457f5b))
* **maint:** use published action versions in bootstrap workflow ([edf3125](https://github.com/stranske/Workflows/commit/edf3125455a1241f22f19042d43f2944144920f1))
* narrow workflow sync acceptance markers ([68841e0](https://github.com/stranske/Workflows/commit/68841e01bead5fe8d60e9fb4270b8865cb9def5f))
* narrow workflow sync acceptance markers ([01a009b](https://github.com/stranske/Workflows/commit/01a009b5d156fa17216d00d616909020fe69299e))
* pass OpenAI embeddings api key as SecretStr ([7761664](https://github.com/stranske/Workflows/commit/77616646727b5ff8a96e3ce74a8f19ecaff71502))
* pass OpenAI embeddings api key as SecretStr ([aa6f19a](https://github.com/stranske/Workflows/commit/aa6f19a0022e396aa2131cc4a78d77dcbfe320f6))
* pass OpenAI embeddings api key as string ([#2255](https://github.com/stranske/Workflows/issues/2255)) ([ee3ef5a](https://github.com/stranske/Workflows/commit/ee3ef5a07526baae974431e9fd40ad4a32895ed9))
* pass OpenAI embeddings api key correctly ([#2253](https://github.com/stranske/Workflows/issues/2253)) ([220e4d5](https://github.com/stranske/Workflows/commit/220e4d503270402f9ab647f40359b9ea770308d9))
* pass PR number to fingerprint persistence ([8daf535](https://github.com/stranske/Workflows/commit/8daf535b83dba502dfd0a290417f4856456bb536))
* pin reusable ci workflows checkout ref ([#2068](https://github.com/stranske/Workflows/issues/2068)) ([1495e2d](https://github.com/stranske/Workflows/commit/1495e2d71e292708d5b41da7cb6cec4f8f806ebd))
* prefer gpt-5.5 for chatgpt codex runs ([#2239](https://github.com/stranske/Workflows/issues/2239)) ([b88c06d](https://github.com/stranske/Workflows/commit/b88c06d19ecf49c441a01560aae61fe10a679b50))
* preserve label-only tracker matching ([#2120](https://github.com/stranske/Workflows/issues/2120)) ([f5e74e0](https://github.com/stranske/Workflows/commit/f5e74e0f1cdf95e8d237d12cdc63bbf53f1f6439))
* preserve metrics after partial parse errors ([44d51b7](https://github.com/stranske/Workflows/commit/44d51b72f58af2242821fae89108ea2c8d4d2d2c))
* preserve metrics after partial parse errors ([088fd4f](https://github.com/stranske/Workflows/commit/088fd4f8bd40479ac83452833a7442a4e4f30eb8))
* read pytest pythonpath configs ([#2226](https://github.com/stranske/Workflows/issues/2226)) ([1889240](https://github.com/stranske/Workflows/commit/18892408ec48b75a020f49435add3abec4be57c0))
* refine packaged test module detection ([#2225](https://github.com/stranske/Workflows/issues/2225)) ([d0a03fc](https://github.com/stranske/Workflows/commit/d0a03fccf2d7417ee2f6dd1179b0ad9cf42a39c1))
* refine test helper dependency detection ([#2222](https://github.com/stranske/Workflows/issues/2222)) ([edca117](https://github.com/stranske/Workflows/commit/edca1176fcce7cbb661e8b639c6f891863d460af))
* require coverage artifacts for coverage guard run ([#2164](https://github.com/stranske/Workflows/issues/2164)) ([c3f0074](https://github.com/stranske/Workflows/commit/c3f00747347439f9bc6f023734df6f8b7aa682c9))
* require tracker identity markers ([#2050](https://github.com/stranske/Workflows/issues/2050)) ([b68d433](https://github.com/stranske/Workflows/commit/b68d433a1f21a6bf420d98ccfad0c650606febb8))
* resolve pythonpath review debt ([#2232](https://github.com/stranske/Workflows/issues/2232)) ([b5491d8](https://github.com/stranske/Workflows/commit/b5491d83a1ef746a37e085ac8a6a80dc2ad62949))
* resolve remaining sync review debt ([6d24b9a](https://github.com/stranske/Workflows/commit/6d24b9a0fd855df3bcec9c55b9fbcd5e26fce02f))
* resolve reusable CI helper checkouts to the pinned ref ([#2346](https://github.com/stranske/Workflows/issues/2346)) ([901210f](https://github.com/stranske/Workflows/commit/901210fe0b09dec38d43c0756cc34c0dd1235330))
* resolve sync helper review debt ([610531f](https://github.com/stranske/Workflows/commit/610531f9d9f2892d22ae5b67df31d05ab3435e98))
* resolve sync helper review debt ([b683275](https://github.com/stranske/Workflows/commit/b683275a9a32a1b8253fc620f9ed3c7584532322))
* resolve sync review followup markers ([c2065bd](https://github.com/stranske/Workflows/commit/c2065bdf597d9e9c08e3cb59a15cd88db4686443))
* resolve sync tracker review debt ([e863c86](https://github.com/stranske/Workflows/commit/e863c860e6d4fffdf2863adf489ae914ad6e3306))
* resolve sync tracker review debt ([bb4d1b9](https://github.com/stranske/Workflows/commit/bb4d1b95248c758f62874494bc115639ed1c7ea8))
* resolve synced API client review debt ([#2250](https://github.com/stranske/Workflows/issues/2250)) ([47cc9bb](https://github.com/stranske/Workflows/commit/47cc9bbc8365faa6f0c7869fd64c1e69a6eda20d))
* resolve synced review debt ([#2248](https://github.com/stranske/Workflows/issues/2248)) ([28ef54c](https://github.com/stranske/Workflows/commit/28ef54ccfac96ef4899536d18eb5b76f6563b29f))
* resolve synced script type hygiene ([551f804](https://github.com/stranske/Workflows/commit/551f804fa083ed5003866b4a391ded2379d05835))
* resolve synced typecheck and gate summary failures ([c989974](https://github.com/stranske/Workflows/commit/c989974d7f676d3acbb6ccaf0e667afa6aca0184))
* resolve WORKFLOWS_STEWARD from env or module location in round2_runner ([#2331](https://github.com/stranske/Workflows/issues/2331)) ([6f80da4](https://github.com/stranske/Workflows/commit/6f80da4f87b9ff818b8fbaa86cce36dbba243058))
* retain langsmith fleet rollup artifact ([#2424](https://github.com/stranske/Workflows/issues/2424)) ([4744865](https://github.com/stranske/Workflows/commit/4744865dd6e59bcbaf6e43dd8e4ae8e9b1c136ce))
* route lock-held instructions to skip in keepalive worker gate ([#2330](https://github.com/stranske/Workflows/issues/2330)) ([af245c2](https://github.com/stranske/Workflows/commit/af245c261bf995439400564d4fccb0c4e97c9f3f))
* sanitize auto-pilot LangSmith env exports ([#2125](https://github.com/stranske/Workflows/issues/2125)) ([93a6c29](https://github.com/stranske/Workflows/commit/93a6c29c9fec486356cf5dd0a01db40177708efd))
* satisfy reusable ci scope mypy ([66e29b2](https://github.com/stranske/Workflows/commit/66e29b2a304168c228987840175c7df26ad0c45f))
* satisfy reusable ci scope mypy ([06166d9](https://github.com/stranske/Workflows/commit/06166d9c0dd483d037c66304a4c5c7abbfb97776))
* satisfy sync criterion ruff lint ([72e3bb4](https://github.com/stranske/Workflows/commit/72e3bb479439dbdbe8cd015608f74b24e07aad9e))
* satisfy sync criterion ruff lint ([ec518ad](https://github.com/stranske/Workflows/commit/ec518adbf5e29242eb50617bbd7c96fb83a1b30c))
* **security:** harden dependency bot actor checks ([#2429](https://github.com/stranske/Workflows/issues/2429)) ([5025c34](https://github.com/stranske/Workflows/commit/5025c34e7da551f266a462c6b644822d98c046e4))
* **selftest:** treat skipped zero-scenario runs as a clean pass ([#2307](https://github.com/stranske/Workflows/issues/2307)) ([a2c839a](https://github.com/stranske/Workflows/commit/a2c839aa3e3541272cb988485fe6a7c3c70d853b))
* simplify embedding provider model support ([#2252](https://github.com/stranske/Workflows/issues/2252)) ([476290c](https://github.com/stranske/Workflows/commit/476290c36aed3e2138298ba6fcb571368eeeac08))
* size round-2 subprocess timeout to full multi-turn budget ([#2334](https://github.com/stranske/Workflows/issues/2334)) ([8eb8a86](https://github.com/stranske/Workflows/commit/8eb8a86f78937299d69cc95504a1973c6f57d58f)), closes [#2326](https://github.com/stranske/Workflows/issues/2326)
* skip trip-planner vendored node modules sync ([#1969](https://github.com/stranske/Workflows/issues/1969)) ([809ee94](https://github.com/stranske/Workflows/commit/809ee94a1e15f0f65008fd6b2c838c22cb75559a))
* spawn agent in new session and use killpg to terminate process group ([#2333](https://github.com/stranske/Workflows/issues/2333)) ([6e7d3ab](https://github.com/stranske/Workflows/commit/6e7d3ab4465a0bdad12a9e46e10d4f43321fa108))
* sync gate summary helper to consumers ([#2427](https://github.com/stranske/Workflows/issues/2427)) ([dc55958](https://github.com/stranske/Workflows/commit/dc55958f8d7dd9eae35af202193df0d24be23eb0))
* sync integration dev tool pins ([#2436](https://github.com/stranske/Workflows/issues/2436)) ([f1babd5](https://github.com/stranske/Workflows/commit/f1babd519099c6705513b7b057b4fb72be45c013))
* sync reference pack helper to consumers ([d157bc1](https://github.com/stranske/Workflows/commit/d157bc1d800b30bf9b0da3d2927da1176342ed70))
* sync reference pack helper to consumers ([d2051ad](https://github.com/stranske/Workflows/commit/d2051ad8b2f401a0d313668e25d9ab3435611d26))
* **sync:** keep Template create-only workflows current ([a4968aa](https://github.com/stranske/Workflows/commit/a4968aaf2fff456b333f4874cd94e3f8b796ffa1))
* **sync:** manage docs/SETUP_CHECKLIST.md via the consumer sync manifest ([#2168](https://github.com/stranske/Workflows/issues/2168)) ([6c539be](https://github.com/stranske/Workflows/commit/6c539bea3232ae494d4d23f623a46ee5331965ad))
* **sync:** retire legacy consumer orchestrator ([#2163](https://github.com/stranske/Workflows/issues/2163)) ([08607f6](https://github.com/stranske/Workflows/commit/08607f6553ee4b376326c59385f0164b9c6f20f1))
* **templates:** add error_classifier.js to sparse-checkout in 5 consumer workflows ([#2398](https://github.com/stranske/Workflows/issues/2398)) ([07e521b](https://github.com/stranske/Workflows/commit/07e521b5044e75c746fbee37c8fc354ff083ecaf))
* **template:** unblock consumer-repo bootstrap (default_workflow_permissions, ci.yml pull_request trigger, guard allowlist) ([#2157](https://github.com/stranske/Workflows/issues/2157)) ([fe0dbbb](https://github.com/stranske/Workflows/commit/fe0dbbbbb2378c1f1cf22640d24ede4531ee84f7))
* type ci triage llm client ([#2437](https://github.com/stranske/Workflows/issues/2437)) ([7267107](https://github.com/stranske/Workflows/commit/726710701c872f70fb6d5325816e7ec862089097))
* unblock app baseline kit typecheck ([#2215](https://github.com/stranske/Workflows/issues/2215)) ([b902b42](https://github.com/stranske/Workflows/commit/b902b42fb1c8f19fcd1312115f23807508bc90f5))
* unblock dev version sync freshness reporting ([#1974](https://github.com/stranske/Workflows/issues/1974)) ([f9dbb10](https://github.com/stranske/Workflows/commit/f9dbb105cb3a639f83224500489fb7eb93155a2c))
* unblock renovate workflow updates ([#2426](https://github.com/stranske/Workflows/issues/2426)) ([dc781a8](https://github.com/stranske/Workflows/commit/dc781a85f1c12baa089f264e7fb25ea06b690857))
* unblock sync template gate failures ([#2217](https://github.com/stranske/Workflows/issues/2217)) ([6c97b27](https://github.com/stranske/Workflows/commit/6c97b27fb653923bd430cdd0f35ffdc27d00d95f))
* use canonical setup checklist maintenance link ([#2216](https://github.com/stranske/Workflows/issues/2216)) ([e2f4fde](https://github.com/stranske/Workflows/commit/e2f4fde21ac787772c8e9f4f8e551498bc543ade))
* use local eligibility action in workflows ([#2116](https://github.com/stranske/Workflows/issues/2116)) ([c5924e6](https://github.com/stranske/Workflows/commit/c5924e6ede6ca3e151e5d24dd09bd3986d9d0483))
* **verifier:** floor verdict at CONCERNS when CI failed on merge commit ([#2271](https://github.com/stranske/Workflows/issues/2271)) ([ec5fd58](https://github.com/stranske/Workflows/commit/ec5fd5862013c03c29f16e36d91bee45807f690a))
* **verifier:** include retry classifier in sparse checkouts ([c5ae1f5](https://github.com/stranske/Workflows/commit/c5ae1f5f7370504f74ee475b197117cb1824c739))
* **verifier:** pass checked PR number to reusable run ([e44246e](https://github.com/stranske/Workflows/commit/e44246ec1cdcfdccaf8c5e28ef7f42b87dce0ad4))
* **workflows:** error_classifier.js in root sparse-checkouts (+ green up the two pre-existing CI failures) ([#2402](https://github.com/stranske/Workflows/issues/2402)) ([494a262](https://github.com/stranske/Workflows/commit/494a2620485b7c18b3b77be62e329bb8504825d6))

## [1.8.0](https://github.com/stranske/Workflows/compare/v1.7.0...v1.8.0) (2026-06-17)


### Features

* **#2336:** add agent-stub garbage collector (prune_agent_stubs.py + maint-84) ([#2339](https://github.com/stranske/Workflows/issues/2339)) ([e43b361](https://github.com/stranske/Workflows/commit/e43b36147923303e27daca30d13ff2f8a0dbf8a4))
* add agent-event-eligibility composite action ([8c7c215](https://github.com/stranske/Workflows/commit/8c7c215cc2a88605684e357d7a53443dc07dcb3a))
* add artifact-cache composite action ([154d5a2](https://github.com/stranske/Workflows/commit/154d5a2e45a4d5428f4545d448a0d7a23a25e1fe))
* add deterministic docs-drift detector (scripts/check_docs_drift.py) ([#2416](https://github.com/stranske/Workflows/issues/2416)) ([c38cdd6](https://github.com/stranske/Workflows/commit/c38cdd6a0b27c60c9adf3d6ea3d2640084048d59))
* add issue-pr-context-assembly helper with token budget caps ([b0a0bc9](https://github.com/stranske/Workflows/commit/b0a0bc9eb5665d3013640157ccdd435eaf73e7bb))
* add path-classifier action ([#2000](https://github.com/stranske/Workflows/issues/2000)) ([c914b9a](https://github.com/stranske/Workflows/commit/c914b9ae05583862a9dcfad5982b4a754889852d))
* add release-please for automated releases ([#2408](https://github.com/stranske/Workflows/issues/2408)) ([4e380d1](https://github.com/stranske/Workflows/commit/4e380d18ed1825156ed6a308a5de3547f3ea47f2))
* add reusable-ci-scope helper for changed-input scenario selection ([6f8c388](https://github.com/stranske/Workflows/commit/6f8c388ef96a8275e101ac71d220dedcb10fe740))
* add Semgrep CE security scan (health-52-semgrep.yml) ([#2375](https://github.com/stranske/Workflows/issues/2375)) ([165f019](https://github.com/stranske/Workflows/commit/165f019bcc2bb4855dac00a7b39681ea3517f6c3))
* add shared runner library for prompt assembly + dispatch debounce ([#2024](https://github.com/stranske/Workflows/issues/2024)) ([cd18b3e](https://github.com/stranske/Workflows/commit/cd18b3e761d6483ec96a1d05a17b4712e5bb0ae3))
* add shared verifier config module ([#2038](https://github.com/stranske/Workflows/issues/2038)) ([7952540](https://github.com/stranske/Workflows/commit/7952540763fe342531e91b73eec1aea25eb28cde))
* add state-fingerprint shared helper for unchanged-state skip ([#1998](https://github.com/stranske/Workflows/issues/1998)) ([ac4b539](https://github.com/stranske/Workflows/commit/ac4b539c324c54ee8b53b0b57be389ee700413da))
* add sync-tracker-state shared library ([7e0c7ee](https://github.com/stranske/Workflows/commit/7e0c7eea16fe30b52124d75c86402616f747e242))
* add sync-tracker-state shared library ([89af857](https://github.com/stranske/Workflows/commit/89af8579f88c3ff7522780eb0ac85caf15d6f8d8))
* **agents:** add Cursor as a keepalive coding agent ([#2317](https://github.com/stranske/Workflows/issues/2317)) ([c505126](https://github.com/stranske/Workflows/commit/c50512601f8511951f2f8cb6549f8f33c94ec3b1))
* **agents:** add Gemini as a keepalive coding agent ([37aa314](https://github.com/stranske/Workflows/commit/37aa31432df0343c898056177c1d0be719ea4046))
* **agents:** wire agent:cursor into the autofix loop (Phase 1b) ([#2321](https://github.com/stranske/Workflows/issues/2321)) ([dbd9985](https://github.com/stranske/Workflows/commit/dbd998579752c0e06f4a429c418969c25430543e))
* **baseline-kit:** JSON/API response snapshot helper (api-snapshot modality) ([#2207](https://github.com/stranske/Workflows/issues/2207)) ([ea8ab51](https://github.com/stranske/Workflows/commit/ea8ab51fe05adb11087c29d0c669814ee50c39c9))
* **ci:** add maint-48 monthly docs-drift audit (seeds a scoped lane-actionable issue) ([#2367](https://github.com/stranske/Workflows/issues/2367)) ([d802198](https://github.com/stranske/Workflows/commit/d802198778bbfecf87904dbf1b4f079cf535959c))
* **ci:** add OpenSSF Scorecard report-only workflow ([#2376](https://github.com/stranske/Workflows/issues/2376)) ([#2377](https://github.com/stranske/Workflows/issues/2377)) ([d901069](https://github.com/stranske/Workflows/commit/d901069f322190b50a2b13540f539baadb267dc2))
* **ci:** add reusable cross-repo smoke workflow ([#2378](https://github.com/stranske/Workflows/issues/2378)) ([036af6c](https://github.com/stranske/Workflows/commit/036af6c05ac4d2f70e87bbd55c3cbaf2e8720220))
* extract auto-pilot transition logic ([#2051](https://github.com/stranske/Workflows/issues/2051)) ([a7bea98](https://github.com/stranske/Workflows/commit/a7bea98803b51d5354f6aac1111c71c5c0373ec7))
* **keepalive:** enforce pause/needs-human guardrails in the loop + level-based sweep ([#2267](https://github.com/stranske/Workflows/issues/2267)) ([#2283](https://github.com/stranske/Workflows/issues/2283)) ([b27df78](https://github.com/stranske/Workflows/commit/b27df78d2b5f28b833f1feefacd91a49d6d5ffeb))
* **maint:** automate fresh-consumer bootstrap GitHub-settings toggles ([#2170](https://github.com/stranske/Workflows/issues/2170)) ([#2171](https://github.com/stranske/Workflows/issues/2171)) ([31cd968](https://github.com/stranske/Workflows/commit/31cd968f3afaf9dc5d72de35afc59ce5b5fff36f))
* register stranske/learning-management-system as first-party consumer ([#2156](https://github.com/stranske/Workflows/issues/2156)) ([a0354c3](https://github.com/stranske/Workflows/commit/a0354c32b35a7c8650a0c5a68cd6775560a794d5))
* **repo-review:** cycle-bind blanket approvals (stale-feedback guard) ([#2272](https://github.com/stranske/Workflows/issues/2272) core) ([#2285](https://github.com/stranske/Workflows/issues/2285)) ([d2488e5](https://github.com/stranske/Workflows/commit/d2488e56fd4cb6838155c05453c6892d300f528b))
* **test:** add bot comment handler fixture coverage ([#2047](https://github.com/stranske/Workflows/issues/2047)) ([9bea92b](https://github.com/stranske/Workflows/commit/9bea92b2a0820719f459e751a448736a1e264704))
* **test:** add contract fixtures for reusable-10-ci-python inputs and artifacts ([#2055](https://github.com/stranske/Workflows/issues/2055)) ([63dc635](https://github.com/stranske/Workflows/commit/63dc635bdd6f9efdcfa44b7f790838004157119b))
* **test:** add fixture coverage for maint-50 tool-version parsing ([#2054](https://github.com/stranske/Workflows/issues/2054)) ([7364038](https://github.com/stranske/Workflows/commit/7364038c84ca597d9d0c8d068e926ba77bc651fd))
* **test:** add issue intake import fixtures ([#2053](https://github.com/stranske/Workflows/issues/2053)) ([6f96675](https://github.com/stranske/Workflows/commit/6f966752317b523305d36dbc3422353852cbef78))
* validate agent registry capacity blocks ([#2353](https://github.com/stranske/Workflows/issues/2353)) ([7d01d66](https://github.com/stranske/Workflows/commit/7d01d669128891cc3257da98e0098752b8a3dd80))
* wire agent-event-eligibility into 8 event-no-op-gate workflows ([#2003](https://github.com/stranske/Workflows/issues/2003)) ([6132c28](https://github.com/stranske/Workflows/commit/6132c28b6a9daef62e4a36f5abda716b1be67b48))
* wire artifact-cache into workflows ([#2042](https://github.com/stranske/Workflows/issues/2042)) ([ba538b0](https://github.com/stranske/Workflows/commit/ba538b0ef3c6f5a323c2fc8ff1ce633b1de25a71))
* wire issue-pr-context-assembly into 5 workflows ([#2026](https://github.com/stranske/Workflows/issues/2026)) ([fdb4c0f](https://github.com/stranske/Workflows/commit/fdb4c0f7ba1b54b7965212c3d27796a8bd640e99))
* wire path-classifier into 4 first-party CI gate workflows (Workflows-side) ([#2001](https://github.com/stranske/Workflows/issues/2001)) ([0e0674d](https://github.com/stranske/Workflows/commit/0e0674d28914e6aab3b434619a8a1d9eecdce149))
* wire reusable-ci-scope into 4 reusable-CI workflows ([#2043](https://github.com/stranske/Workflows/issues/2043)) ([c5c29ac](https://github.com/stranske/Workflows/commit/c5c29acf03a96b7f81ed5919b5d646d33f52e929))
* wire runner library into workflows ([#2027](https://github.com/stranske/Workflows/issues/2027)) ([f12a97b](https://github.com/stranske/Workflows/commit/f12a97b1bbbe684b20eb07c892100b63ce4e38b0))
* wire shared verifier config ([#2041](https://github.com/stranske/Workflows/issues/2041)) ([6bfb733](https://github.com/stranske/Workflows/commit/6bfb733d277a8132c5f1b2b98a77740c2906400e))
* wire state-fingerprint into 6 unchanged-state-skip workflows ([#2002](https://github.com/stranske/Workflows/issues/2002)) ([98f18b8](https://github.com/stranske/Workflows/commit/98f18b8cb57e94ee34ed9a00344a1e3d8a02abd2))
* wire sync-tracker-state library into sync workflows ([#2025](https://github.com/stranske/Workflows/issues/2025)) ([129cfc0](https://github.com/stranske/Workflows/commit/129cfc00ee80ee14ca0860e7fe1a573435653ebc))


### Bug Fixes

* add artifact cache consumer template ([f870067](https://github.com/stranske/Workflows/commit/f87006724d2e6f588038d315f4d3ea23bf00c16d))
* add artifact cache consumer template ([ada487e](https://github.com/stranske/Workflows/commit/ada487ed1410dc7a0fcb395186504cf08971880b))
* address Collab Admin sync review blockers ([8ac4b6f](https://github.com/stranske/Workflows/commit/8ac4b6f73d03ff7d98bd126c20e52e574c38a946))
* address consumer sync review feedback ([9c68799](https://github.com/stranske/Workflows/commit/9c687996e48384e41529dbffb25ac37d0d14f63c))
* address current sync review blockers ([d9a92a4](https://github.com/stranske/Workflows/commit/d9a92a4ff0545eff99b7bf7aada93c6cfbbfaea6))
* address current sync review blockers ([38d53d3](https://github.com/stranske/Workflows/commit/38d53d35018cab2c6352ce5910ec0d2514b45f55))
* address final sync review debt ([#2069](https://github.com/stranske/Workflows/issues/2069)) ([b944e1c](https://github.com/stranske/Workflows/commit/b944e1c6ae70e10fbc612d543957e524b09785fc))
* address refreshed sync review blockers ([#1945](https://github.com/stranske/Workflows/issues/1945)) ([f896bcb](https://github.com/stranske/Workflows/commit/f896bcbf71356eb95128062f53c1a8ccd7bae9d5))
* address replacement sync review blockers ([#2060](https://github.com/stranske/Workflows/issues/2060)) ([e09cfbb](https://github.com/stranske/Workflows/commit/e09cfbb411eabab32448e148ba491675d40e0f22))
* address replacement sync review debt ([3990dcb](https://github.com/stranske/Workflows/commit/3990dcbc47af3ddf1528d69373776744e8cf880c))
* address replacement sync review debt ([12c598a](https://github.com/stranske/Workflows/commit/12c598ad5be15b7e08da0eb44182978e8d0cf87a))
* address sync helper review debt ([50ad3bc](https://github.com/stranske/Workflows/commit/50ad3bca0d53b081e743f2603444ed2888d692e6))
* address sync helper review debt ([45e0058](https://github.com/stranske/Workflows/commit/45e00580ea8e59626e59dea71b0a41bb84959512))
* address sync review automation debt ([#2062](https://github.com/stranske/Workflows/issues/2062)) ([1339094](https://github.com/stranske/Workflows/commit/1339094087e2552adb4be8fc19391a65f6a6dc25))
* address sync review blockers ([#2058](https://github.com/stranske/Workflows/issues/2058)) ([2f3ae1d](https://github.com/stranske/Workflows/commit/2f3ae1dfdacf716ca9d39be9cc05160190765bf0))
* address sync review blockers ([#2059](https://github.com/stranske/Workflows/issues/2059)) ([8b12c11](https://github.com/stranske/Workflows/commit/8b12c11376e4c87f0f3def88c8b34c302d5c4b5a))
* address sync review feedback ([a3b2043](https://github.com/stranske/Workflows/commit/a3b2043b02fb08f2c1dc60f62ff168ea2509cf5e))
* address sync review feedback ([c8253fb](https://github.com/stranske/Workflows/commit/c8253fbc3e10f8a3a74e1b79dce7dd05b54caf80))
* address sync review feedback ([b975c90](https://github.com/stranske/Workflows/commit/b975c900bcb4fa40d9ab04ad6cf78485f7933469))
* address sync review follow-ups ([#2119](https://github.com/stranske/Workflows/issues/2119)) ([f3098b7](https://github.com/stranske/Workflows/commit/f3098b759f619007b4850f52956ef7525273f651))
* address sync review followups ([#2063](https://github.com/stranske/Workflows/issues/2063)) ([be246c1](https://github.com/stranske/Workflows/commit/be246c17ba7041107c4a0fc5c4cf6e6ccaf46505))
* address sync review helper feedback ([#2040](https://github.com/stranske/Workflows/issues/2040)) ([5f2cdce](https://github.com/stranske/Workflows/commit/5f2cdcefbc90142e95a564351f84900315915214))
* address sync review rerun blockers ([598469d](https://github.com/stranske/Workflows/commit/598469d200e8498c131c169d7d319abeaa2c4036))
* address sync review rerun blockers ([186176a](https://github.com/stranske/Workflows/commit/186176ae9398873d41e1bc1781aade98b93ccfbc))
* address sync review source blockers ([#1940](https://github.com/stranske/Workflows/issues/1940)) ([3546ba5](https://github.com/stranske/Workflows/commit/3546ba58036e097e10202e05d49ac20ca6d860d5))
* address sync review source context regressions ([#1957](https://github.com/stranske/Workflows/issues/1957)) ([aae9aaf](https://github.com/stranske/Workflows/commit/aae9aaf0f5abb9041cdf29cd628d89bc53addd73))
* address sync source review blockers ([#1941](https://github.com/stranske/Workflows/issues/1941)) ([e8b35a3](https://github.com/stranske/Workflows/commit/e8b35a3c9216220c2f00dd01de6803798c9785f8))
* align autofix tool pin ownership ([#1971](https://github.com/stranske/Workflows/issues/1971)) ([f185e71](https://github.com/stranske/Workflows/commit/f185e71e4672169088c37a5a16132587045a21ba))
* align weekly metrics review contracts ([31af196](https://github.com/stranske/Workflows/commit/31af196c0530471372ed3ce6c5740caba0bf40fb))
* allow post ci summary path execution ([a03c6ff](https://github.com/stranske/Workflows/commit/a03c6ff48a237a1725df2f34ed0a44d978e70e41))
* allow post ci summary path execution ([5e0c177](https://github.com/stranske/Workflows/commit/5e0c177293ff5e0e67f28a8a96e34b512bd2952f))
* **app-baseline-kit:** ship PEP 561 py.typed marker ([#2204](https://github.com/stranske/Workflows/issues/2204)) ([13f9488](https://github.com/stranske/Workflows/commit/13f94883220bbfb0ca69a4666fb44a49e0ae8172))
* **autofix:** remove invalid workflow_job trigger from consumer template ([#2111](https://github.com/stranske/Workflows/issues/2111)) ([9c0b8fe](https://github.com/stranske/Workflows/commit/9c0b8fe56a3ae867ab8b704675ed1c6f4e683a56))
* avoid packaged test submodule masking ([29b5a38](https://github.com/stranske/Workflows/commit/29b5a38c8206e6de9b2f054744252ef885ad61c2))
* **backplane:** conformance gate skips on missing run envelope ([a16f3c4](https://github.com/stranske/Workflows/commit/a16f3c41e0ce8d22a42711c0dbf7a757599411db))
* bound coverage guard artifact discovery ([#2166](https://github.com/stranske/Workflows/issues/2166)) ([f264f8f](https://github.com/stranske/Workflows/commit/f264f8f4d2e56d46597f6eb9d404ff8153108476))
* bump claude code review action ([#2084](https://github.com/stranske/Workflows/issues/2084)) ([3365ea9](https://github.com/stranske/Workflows/commit/3365ea99cf254fdbe7ec244041a32209cbf42dd9))
* bump claude code review action ([#2147](https://github.com/stranske/Workflows/issues/2147)) ([8748c0b](https://github.com/stranske/Workflows/commit/8748c0b2c7e5854627469cc9073bae160c596fc7))
* bump Codex CLI for gpt-5.5 runs ([e84cd3d](https://github.com/stranske/Workflows/commit/e84cd3dbfc1af85333e6956c4b1f8186f0b7dafa))
* bump shared consumer workflow actions ([#2146](https://github.com/stranske/Workflows/issues/2146)) ([42b3291](https://github.com/stranske/Workflows/commit/42b3291c7a2f2d4b42c7e86116f319ca7d758170))
* bump shared llm dependency pins ([#2149](https://github.com/stranske/Workflows/issues/2149)) ([a450c06](https://github.com/stranske/Workflows/commit/a450c067ee36f630e3c12f45f932ea1cabea9cfc))
* bump synced Claude Code action pin ([#1970](https://github.com/stranske/Workflows/issues/1970)) ([05403e0](https://github.com/stranske/Workflows/commit/05403e0d20069547296171cad4951f8a9b815c1c))
* bump workflow llm anthropic pin ([#2061](https://github.com/stranske/Workflows/issues/2061)) ([7305a59](https://github.com/stranske/Workflows/commit/7305a59b70c54dc97b06bf328e5dd5a6a807e318))
* carry forward sync review followups ([#2117](https://github.com/stranske/Workflows/issues/2117)) ([aa5fca7](https://github.com/stranske/Workflows/commit/aa5fca74c8cf97d74d6847359c580925402f1080))
* cast ci triage llm clients ([#2439](https://github.com/stranske/Workflows/issues/2439)) ([0619452](https://github.com/stranske/Workflows/commit/061945267375b07e3af048440ee9bd1802a825d1))
* centralize checklist placeholder handling ([75c8462](https://github.com/stranske/Workflows/commit/75c8462e543d885f5a398a6d2e47d0767dd61018))
* clarify embedding provider import errors ([4f80749](https://github.com/stranske/Workflows/commit/4f80749627cee044886040427f6f0b1a6a1dbd8a))
* clear stale human blockers on keepalive success ([b01968e](https://github.com/stranske/Workflows/commit/b01968e878c83c83c949e894de5c64c0b4bfb48b))
* close remaining sync review debt ([#2065](https://github.com/stranske/Workflows/issues/2065)) ([bbb552d](https://github.com/stranske/Workflows/commit/bbb552da057ae61d4473d43c4e9305cbed1aabf2))
* collect priority weekly artifacts from producers ([#1946](https://github.com/stranske/Workflows/issues/1946)) ([559c763](https://github.com/stranske/Workflows/commit/559c76326138b8e3fc9720d212747bbe2556ea3f))
* complete metrics NDJSON parser consolidation ([7d1021d](https://github.com/stranske/Workflows/commit/7d1021db9485662bc1bec8db77a43a4229f7773a))
* consolidate 4 local _read_ndjson copies to canonical ndjson_parser ([#2340](https://github.com/stranske/Workflows/issues/2340)) ([c850cbf](https://github.com/stranske/Workflows/commit/c850cbf57ac1f2fa6808cc2ba54c0fa3823523d8))
* count LangSmith trace URL coverage ([#2124](https://github.com/stranske/Workflows/issues/2124)) ([a616da4](https://github.com/stranske/Workflows/commit/a616da4b1f32ae745f1fc2e12da7c7f4cabf5960))
* **cursor:** default cursor-agent to --model auto (stop gpt-5.5 Max API burn) ([#2381](https://github.com/stranske/Workflows/issues/2381)) ([4afc44f](https://github.com/stranske/Workflows/commit/4afc44f33f046597179d66097473897bc05d732f))
* **deps:** regenerate stale requirements.lock + reconcile pytest pin ([#2404](https://github.com/stranske/Workflows/issues/2404)) ([4e5f6fa](https://github.com/stranske/Workflows/commit/4e5f6fa38b5a6dc56656b5b1079d97229b549ad8))
* detect workflow sync feedback context ([#2032](https://github.com/stranske/Workflows/issues/2032)) ([8226332](https://github.com/stranske/Workflows/commit/8226332fd9e28145d7c2440ec3a464357a3901f4))
* dispose draft keepalive PRs ([42dcbe8](https://github.com/stranske/Workflows/commit/42dcbe8341656e395a224af981a22d19feb5f50f))
* dispose draft keepalive PRs ([7b0d88b](https://github.com/stranske/Workflows/commit/7b0d88bf8097cf85faf58f62ce3fc123a6f945b3))
* **docs:** register agents-keepalive-sweep.yml in workflow inventories + EXPECTED_NAMES ([#2286](https://github.com/stranske/Workflows/issues/2286)) ([c22c889](https://github.com/stranske/Workflows/commit/c22c889a637275fb101de7bceee332b0e2490100))
* drop placeholder checklist rows ([f6cea45](https://github.com/stranske/Workflows/commit/f6cea4550208687bf62561c35d186840f09b7e82))
* enforce Health 74 template drift guard ([#2358](https://github.com/stranske/Workflows/issues/2358)) ([88d7850](https://github.com/stranske/Workflows/commit/88d785032302e8cc663cd096f5bea47a85f403b7)), closes [#2344](https://github.com/stranske/Workflows/issues/2344)
* fall back to assembled claude prompt path ([#2067](https://github.com/stranske/Workflows/issues/2067)) ([84e7196](https://github.com/stranske/Workflows/commit/84e71963921e3e703f7e07fb90e991f7a3a6b205))
* finaliseSkip writes skip-count marker comment (issue [#2325](https://github.com/stranske/Workflows/issues/2325)) ([#2332](https://github.com/stranske/Workflows/issues/2332)) ([b5a326b](https://github.com/stranske/Workflows/commit/b5a326b0516f3c3b6b3773406208f2c5698143d9))
* group runtime dependency bumps ([7c07a3a](https://github.com/stranske/Workflows/commit/7c07a3ada881a542e10d94247013975f4889a854))
* group workflow llm dependency pins ([#2083](https://github.com/stranske/Workflows/issues/2083)) ([c6f2c49](https://github.com/stranske/Workflows/commit/c6f2c49d13a000bc69b9f7015ce80566cddc083b))
* **guard:** allow Wave 0 deprecated-workflow removals through Health 45 guard ([#2007](https://github.com/stranske/Workflows/issues/2007)) ([9a87e88](https://github.com/stranske/Workflows/commit/9a87e88315550c8f246817bb77e665f6d6c9d267))
* harden issue PR context marker decoding ([fd74ac9](https://github.com/stranske/Workflows/commit/fd74ac90fc51c23d4df0b7666622c6ac2688dbcb))
* harden pytest config discovery ([#2227](https://github.com/stranske/Workflows/issues/2227)) ([2a89714](https://github.com/stranske/Workflows/commit/2a89714b84903864def14a373de040147089c63d))
* harden pytest config pythonpath detection ([#2231](https://github.com/stranske/Workflows/issues/2231)) ([60ddb56](https://github.com/stranske/Workflows/commit/60ddb5615a7f1eabce1c5a52e3d0ee6df96ce1c3))
* harden sync review context storage ([3ec58b7](https://github.com/stranske/Workflows/commit/3ec58b79c2d54b0c3c13b9ba64ddc05fb541af17))
* harden sync review source fixes ([3156439](https://github.com/stranske/Workflows/commit/3156439a64571bde3e8a9ba655fb2b00b92a0849))
* harden synced dependency tooling ([08efd8a](https://github.com/stranske/Workflows/commit/08efd8ad97f9040a2db12c9167fda66648e30693))
* harden synced metrics parser ([5646eec](https://github.com/stranske/Workflows/commit/5646eec72d8a26c1bb053d602c977153c74cfadc))
* harden synced metrics parser ([4590511](https://github.com/stranske/Workflows/commit/459051114fd11b1a930ea04d0344e69dbad7f359))
* harden synced post-ci helpers ([#2433](https://github.com/stranske/Workflows/issues/2433)) ([adcfb62](https://github.com/stranske/Workflows/commit/adcfb6297a1243e1282eefc107e86fe2c3fe8a32))
* harden synced runner helpers ([#2044](https://github.com/stranske/Workflows/issues/2044)) ([2e359bb](https://github.com/stranske/Workflows/commit/2e359bbf806cd2871d608dc10475e3b2d2d81dcb))
* harden tracker matching and eligibility checkout ([#2121](https://github.com/stranske/Workflows/issues/2121)) ([40d5594](https://github.com/stranske/Workflows/commit/40d5594478a15aaa02c86d80d17ab5a243b0a7c6))
* **health-74:** re-baseline 7 stale template-drift allowlist entries ([#2397](https://github.com/stranske/Workflows/issues/2397)) ([f6378d5](https://github.com/stranske/Workflows/commit/f6378d53a36192ee1a17c9588be7c67a5b5df18c))
* ignore test helper modules in dependency sync ([#2221](https://github.com/stranske/Workflows/issues/2221)) ([221a83f](https://github.com/stranske/Workflows/commit/221a83f7799169d25da52aff4e26b1c82b103bd4))
* include manifest path in contract load errors ([#2218](https://github.com/stranske/Workflows/issues/2218)) ([0833781](https://github.com/stranske/Workflows/commit/083378150435ce77df939ce9d3a5274029084ccf))
* infer agent from branch before falling back to default ([91fda11](https://github.com/stranske/Workflows/commit/91fda1154140ed40fc5d195fe4c1e406e5263e72))
* **integration:** sync pytest template pin ([#2432](https://github.com/stranske/Workflows/issues/2432)) ([c9890a4](https://github.com/stranske/Workflows/commit/c9890a41ccd38bb89c0bdd3bf776c77d6f707d20))
* **issue-pr-context:** floor token estimate at chars/4 to honor budget on compressible inputs ([#2035](https://github.com/stranske/Workflows/issues/2035)) ([14712a7](https://github.com/stranske/Workflows/commit/14712a74486e8cc0325e7a818896dd75b32865ec))
* keep autofix pins out of template sync ([4a242d0](https://github.com/stranske/Workflows/commit/4a242d0dee51ed00e3a271e3441af475ffbb0597))
* keep dev tool sync pins exact ([#2438](https://github.com/stranske/Workflows/issues/2438)) ([2e6a216](https://github.com/stranske/Workflows/commit/2e6a216df056fddbea5fbb91171288137485fb4c))
* keep OpenAI embedding api key runtime-compatible ([d6671de](https://github.com/stranske/Workflows/commit/d6671de8acc0e2116ff750242503d71abeed5e5f))
* keep OpenAI embedding api key runtime-compatible ([ed2b6d1](https://github.com/stranske/Workflows/commit/ed2b6d12b00eb2ba419ca562744195e03132f44b))
* keep OpenAI embedding key typed ([dac84c9](https://github.com/stranske/Workflows/commit/dac84c9ea5fb5a3269de9ce10caa134d16f57886))
* keep packaged test helper detection ([f375fd1](https://github.com/stranske/Workflows/commit/f375fd1c92f6cb0569f4c793dd1885eb49e698f2))
* keep synced metrics script self-contained ([6456318](https://github.com/stranske/Workflows/commit/6456318693452d93e6e4be49edb4f82ba62e883a))
* keep synced metrics script self-contained ([ca668dd](https://github.com/stranske/Workflows/commit/ca668dd1d60b54742ef3a94edfa96b7ef857e648))
* keepalive no-checklist handling + state-fingerprint 401/403 fallback ([#2010](https://github.com/stranske/Workflows/issues/2010)) ([3e95db2](https://github.com/stranske/Workflows/commit/3e95db222c008dacb5eedb7f74d5c6c288bf494b))
* **keepalive:** bound completed run-cap lookback ([#2322](https://github.com/stranske/Workflows/issues/2322)) ([0af9af7](https://github.com/stranske/Workflows/commit/0af9af7babd27ce1c5e3664149f610b83f9e12f6))
* **keepalive:** honor dry-run for post-work mutations ([#2269](https://github.com/stranske/Workflows/issues/2269)) ([#2293](https://github.com/stranske/Workflows/issues/2293)) ([d82b31b](https://github.com/stranske/Workflows/commit/d82b31b2a72d33635fda5c9f456f2decd8c78dff))
* **keepalive:** normaliseConfig preserves verifier_agent / progress_review_threshold / complete_gate_failure_rounds ([#2329](https://github.com/stranske/Workflows/issues/2329)) ([72e7551](https://github.com/stranske/Workflows/commit/72e75514601b68e2e8c7105c987d31da8bc5db4c))
* **langsmith:** stop zero-signal dashboard churn ([#2273](https://github.com/stranske/Workflows/issues/2273)) ([f5fcb08](https://github.com/stranske/Workflows/commit/f5fcb088dbca9cadd5ac0292e8b1dcfc0fc10ee0))
* **maint-65:** add idempotent label docs sync tests ([#1992](https://github.com/stranske/Workflows/issues/1992)) ([d5fd721](https://github.com/stranske/Workflows/commit/d5fd721f4039f5c4222cf03167d6db358560a3cc))
* **maint-69:** open ops issue on sync failure ([#1977](https://github.com/stranske/Workflows/issues/1977)) ([256b29c](https://github.com/stranske/Workflows/commit/256b29ca07a2b8fd6f566f55097eabb674457f5b))
* **maint:** use published action versions in bootstrap workflow ([edf3125](https://github.com/stranske/Workflows/commit/edf3125455a1241f22f19042d43f2944144920f1))
* narrow workflow sync acceptance markers ([68841e0](https://github.com/stranske/Workflows/commit/68841e01bead5fe8d60e9fb4270b8865cb9def5f))
* narrow workflow sync acceptance markers ([01a009b](https://github.com/stranske/Workflows/commit/01a009b5d156fa17216d00d616909020fe69299e))
* pass OpenAI embeddings api key as SecretStr ([7761664](https://github.com/stranske/Workflows/commit/77616646727b5ff8a96e3ce74a8f19ecaff71502))
* pass OpenAI embeddings api key as SecretStr ([aa6f19a](https://github.com/stranske/Workflows/commit/aa6f19a0022e396aa2131cc4a78d77dcbfe320f6))
* pass OpenAI embeddings api key as string ([#2255](https://github.com/stranske/Workflows/issues/2255)) ([ee3ef5a](https://github.com/stranske/Workflows/commit/ee3ef5a07526baae974431e9fd40ad4a32895ed9))
* pass OpenAI embeddings api key correctly ([#2253](https://github.com/stranske/Workflows/issues/2253)) ([220e4d5](https://github.com/stranske/Workflows/commit/220e4d503270402f9ab647f40359b9ea770308d9))
* pass PR number to fingerprint persistence ([8daf535](https://github.com/stranske/Workflows/commit/8daf535b83dba502dfd0a290417f4856456bb536))
* pin reusable ci workflows checkout ref ([#2068](https://github.com/stranske/Workflows/issues/2068)) ([1495e2d](https://github.com/stranske/Workflows/commit/1495e2d71e292708d5b41da7cb6cec4f8f806ebd))
* prefer gpt-5.5 for chatgpt codex runs ([#2239](https://github.com/stranske/Workflows/issues/2239)) ([b88c06d](https://github.com/stranske/Workflows/commit/b88c06d19ecf49c441a01560aae61fe10a679b50))
* preserve label-only tracker matching ([#2120](https://github.com/stranske/Workflows/issues/2120)) ([f5e74e0](https://github.com/stranske/Workflows/commit/f5e74e0f1cdf95e8d237d12cdc63bbf53f1f6439))
* preserve metrics after partial parse errors ([44d51b7](https://github.com/stranske/Workflows/commit/44d51b72f58af2242821fae89108ea2c8d4d2d2c))
* preserve metrics after partial parse errors ([088fd4f](https://github.com/stranske/Workflows/commit/088fd4f8bd40479ac83452833a7442a4e4f30eb8))
* read pytest pythonpath configs ([#2226](https://github.com/stranske/Workflows/issues/2226)) ([1889240](https://github.com/stranske/Workflows/commit/18892408ec48b75a020f49435add3abec4be57c0))
* refine packaged test module detection ([#2225](https://github.com/stranske/Workflows/issues/2225)) ([d0a03fc](https://github.com/stranske/Workflows/commit/d0a03fccf2d7417ee2f6dd1179b0ad9cf42a39c1))
* refine test helper dependency detection ([#2222](https://github.com/stranske/Workflows/issues/2222)) ([edca117](https://github.com/stranske/Workflows/commit/edca1176fcce7cbb661e8b639c6f891863d460af))
* require coverage artifacts for coverage guard run ([#2164](https://github.com/stranske/Workflows/issues/2164)) ([c3f0074](https://github.com/stranske/Workflows/commit/c3f00747347439f9bc6f023734df6f8b7aa682c9))
* require tracker identity markers ([#2050](https://github.com/stranske/Workflows/issues/2050)) ([b68d433](https://github.com/stranske/Workflows/commit/b68d433a1f21a6bf420d98ccfad0c650606febb8))
* resolve pythonpath review debt ([#2232](https://github.com/stranske/Workflows/issues/2232)) ([b5491d8](https://github.com/stranske/Workflows/commit/b5491d83a1ef746a37e085ac8a6a80dc2ad62949))
* resolve remaining sync review debt ([6d24b9a](https://github.com/stranske/Workflows/commit/6d24b9a0fd855df3bcec9c55b9fbcd5e26fce02f))
* resolve reusable CI helper checkouts to the pinned ref ([#2346](https://github.com/stranske/Workflows/issues/2346)) ([901210f](https://github.com/stranske/Workflows/commit/901210fe0b09dec38d43c0756cc34c0dd1235330))
* resolve sync helper review debt ([610531f](https://github.com/stranske/Workflows/commit/610531f9d9f2892d22ae5b67df31d05ab3435e98))
* resolve sync helper review debt ([b683275](https://github.com/stranske/Workflows/commit/b683275a9a32a1b8253fc620f9ed3c7584532322))
* resolve sync review followup markers ([c2065bd](https://github.com/stranske/Workflows/commit/c2065bdf597d9e9c08e3cb59a15cd88db4686443))
* resolve sync tracker review debt ([e863c86](https://github.com/stranske/Workflows/commit/e863c860e6d4fffdf2863adf489ae914ad6e3306))
* resolve sync tracker review debt ([bb4d1b9](https://github.com/stranske/Workflows/commit/bb4d1b95248c758f62874494bc115639ed1c7ea8))
* resolve synced API client review debt ([#2250](https://github.com/stranske/Workflows/issues/2250)) ([47cc9bb](https://github.com/stranske/Workflows/commit/47cc9bbc8365faa6f0c7869fd64c1e69a6eda20d))
* resolve synced review debt ([#2248](https://github.com/stranske/Workflows/issues/2248)) ([28ef54c](https://github.com/stranske/Workflows/commit/28ef54ccfac96ef4899536d18eb5b76f6563b29f))
* resolve synced script type hygiene ([551f804](https://github.com/stranske/Workflows/commit/551f804fa083ed5003866b4a391ded2379d05835))
* resolve synced typecheck and gate summary failures ([c989974](https://github.com/stranske/Workflows/commit/c989974d7f676d3acbb6ccaf0e667afa6aca0184))
* resolve WORKFLOWS_STEWARD from env or module location in round2_runner ([#2331](https://github.com/stranske/Workflows/issues/2331)) ([6f80da4](https://github.com/stranske/Workflows/commit/6f80da4f87b9ff818b8fbaa86cce36dbba243058))
* retain langsmith fleet rollup artifact ([#2424](https://github.com/stranske/Workflows/issues/2424)) ([4744865](https://github.com/stranske/Workflows/commit/4744865dd6e59bcbaf6e43dd8e4ae8e9b1c136ce))
* route lock-held instructions to skip in keepalive worker gate ([#2330](https://github.com/stranske/Workflows/issues/2330)) ([af245c2](https://github.com/stranske/Workflows/commit/af245c261bf995439400564d4fccb0c4e97c9f3f))
* sanitize auto-pilot LangSmith env exports ([#2125](https://github.com/stranske/Workflows/issues/2125)) ([93a6c29](https://github.com/stranske/Workflows/commit/93a6c29c9fec486356cf5dd0a01db40177708efd))
* satisfy reusable ci scope mypy ([66e29b2](https://github.com/stranske/Workflows/commit/66e29b2a304168c228987840175c7df26ad0c45f))
* satisfy reusable ci scope mypy ([06166d9](https://github.com/stranske/Workflows/commit/06166d9c0dd483d037c66304a4c5c7abbfb97776))
* satisfy sync criterion ruff lint ([72e3bb4](https://github.com/stranske/Workflows/commit/72e3bb479439dbdbe8cd015608f74b24e07aad9e))
* satisfy sync criterion ruff lint ([ec518ad](https://github.com/stranske/Workflows/commit/ec518adbf5e29242eb50617bbd7c96fb83a1b30c))
* **security:** harden dependency bot actor checks ([#2429](https://github.com/stranske/Workflows/issues/2429)) ([5025c34](https://github.com/stranske/Workflows/commit/5025c34e7da551f266a462c6b644822d98c046e4))
* **selftest:** treat skipped zero-scenario runs as a clean pass ([#2307](https://github.com/stranske/Workflows/issues/2307)) ([a2c839a](https://github.com/stranske/Workflows/commit/a2c839aa3e3541272cb988485fe6a7c3c70d853b))
* simplify embedding provider model support ([#2252](https://github.com/stranske/Workflows/issues/2252)) ([476290c](https://github.com/stranske/Workflows/commit/476290c36aed3e2138298ba6fcb571368eeeac08))
* size round-2 subprocess timeout to full multi-turn budget ([#2334](https://github.com/stranske/Workflows/issues/2334)) ([8eb8a86](https://github.com/stranske/Workflows/commit/8eb8a86f78937299d69cc95504a1973c6f57d58f)), closes [#2326](https://github.com/stranske/Workflows/issues/2326)
* skip trip-planner vendored node modules sync ([#1969](https://github.com/stranske/Workflows/issues/1969)) ([809ee94](https://github.com/stranske/Workflows/commit/809ee94a1e15f0f65008fd6b2c838c22cb75559a))
* spawn agent in new session and use killpg to terminate process group ([#2333](https://github.com/stranske/Workflows/issues/2333)) ([6e7d3ab](https://github.com/stranske/Workflows/commit/6e7d3ab4465a0bdad12a9e46e10d4f43321fa108))
* sync gate summary helper to consumers ([#2427](https://github.com/stranske/Workflows/issues/2427)) ([dc55958](https://github.com/stranske/Workflows/commit/dc55958f8d7dd9eae35af202193df0d24be23eb0))
* sync integration dev tool pins ([#2436](https://github.com/stranske/Workflows/issues/2436)) ([f1babd5](https://github.com/stranske/Workflows/commit/f1babd519099c6705513b7b057b4fb72be45c013))
* sync reference pack helper to consumers ([d157bc1](https://github.com/stranske/Workflows/commit/d157bc1d800b30bf9b0da3d2927da1176342ed70))
* sync reference pack helper to consumers ([d2051ad](https://github.com/stranske/Workflows/commit/d2051ad8b2f401a0d313668e25d9ab3435611d26))
* **sync:** keep Template create-only workflows current ([a4968aa](https://github.com/stranske/Workflows/commit/a4968aaf2fff456b333f4874cd94e3f8b796ffa1))
* **sync:** manage docs/SETUP_CHECKLIST.md via the consumer sync manifest ([#2168](https://github.com/stranske/Workflows/issues/2168)) ([6c539be](https://github.com/stranske/Workflows/commit/6c539bea3232ae494d4d23f623a46ee5331965ad))
* **sync:** retire legacy consumer orchestrator ([#2163](https://github.com/stranske/Workflows/issues/2163)) ([08607f6](https://github.com/stranske/Workflows/commit/08607f6553ee4b376326c59385f0164b9c6f20f1))
* **templates:** add error_classifier.js to sparse-checkout in 5 consumer workflows ([#2398](https://github.com/stranske/Workflows/issues/2398)) ([07e521b](https://github.com/stranske/Workflows/commit/07e521b5044e75c746fbee37c8fc354ff083ecaf))
* **template:** unblock consumer-repo bootstrap (default_workflow_permissions, ci.yml pull_request trigger, guard allowlist) ([#2157](https://github.com/stranske/Workflows/issues/2157)) ([fe0dbbb](https://github.com/stranske/Workflows/commit/fe0dbbbbb2378c1f1cf22640d24ede4531ee84f7))
* type ci triage llm client ([#2437](https://github.com/stranske/Workflows/issues/2437)) ([7267107](https://github.com/stranske/Workflows/commit/726710701c872f70fb6d5325816e7ec862089097))
* unblock app baseline kit typecheck ([#2215](https://github.com/stranske/Workflows/issues/2215)) ([b902b42](https://github.com/stranske/Workflows/commit/b902b42fb1c8f19fcd1312115f23807508bc90f5))
* unblock dev version sync freshness reporting ([#1974](https://github.com/stranske/Workflows/issues/1974)) ([f9dbb10](https://github.com/stranske/Workflows/commit/f9dbb105cb3a639f83224500489fb7eb93155a2c))
* unblock renovate workflow updates ([#2426](https://github.com/stranske/Workflows/issues/2426)) ([dc781a8](https://github.com/stranske/Workflows/commit/dc781a85f1c12baa089f264e7fb25ea06b690857))
* unblock sync template gate failures ([#2217](https://github.com/stranske/Workflows/issues/2217)) ([6c97b27](https://github.com/stranske/Workflows/commit/6c97b27fb653923bd430cdd0f35ffdc27d00d95f))
* use canonical setup checklist maintenance link ([#2216](https://github.com/stranske/Workflows/issues/2216)) ([e2f4fde](https://github.com/stranske/Workflows/commit/e2f4fde21ac787772c8e9f4f8e551498bc543ade))
* use local eligibility action in workflows ([#2116](https://github.com/stranske/Workflows/issues/2116)) ([c5924e6](https://github.com/stranske/Workflows/commit/c5924e6ede6ca3e151e5d24dd09bd3986d9d0483))
* **verifier:** floor verdict at CONCERNS when CI failed on merge commit ([#2271](https://github.com/stranske/Workflows/issues/2271)) ([ec5fd58](https://github.com/stranske/Workflows/commit/ec5fd5862013c03c29f16e36d91bee45807f690a))
* **verifier:** include retry classifier in sparse checkouts ([c5ae1f5](https://github.com/stranske/Workflows/commit/c5ae1f5f7370504f74ee475b197117cb1824c739))
* **verifier:** pass checked PR number to reusable run ([e44246e](https://github.com/stranske/Workflows/commit/e44246ec1cdcfdccaf8c5e28ef7f42b87dce0ad4))
* **workflows:** error_classifier.js in root sparse-checkouts (+ green up the two pre-existing CI failures) ([#2402](https://github.com/stranske/Workflows/issues/2402)) ([494a262](https://github.com/stranske/Workflows/commit/494a2620485b7c18b3b77be62e329bb8504825d6))

## [1.7.0](https://github.com/stranske/Workflows/compare/v1.6.0...v1.7.0) (2026-06-17)


### Features

* **#2336:** add agent-stub garbage collector (prune_agent_stubs.py + maint-84) ([#2339](https://github.com/stranske/Workflows/issues/2339)) ([e43b361](https://github.com/stranske/Workflows/commit/e43b36147923303e27daca30d13ff2f8a0dbf8a4))
* add agent-event-eligibility composite action ([8c7c215](https://github.com/stranske/Workflows/commit/8c7c215cc2a88605684e357d7a53443dc07dcb3a))
* add artifact-cache composite action ([154d5a2](https://github.com/stranske/Workflows/commit/154d5a2e45a4d5428f4545d448a0d7a23a25e1fe))
* add deterministic docs-drift detector (scripts/check_docs_drift.py) ([#2416](https://github.com/stranske/Workflows/issues/2416)) ([c38cdd6](https://github.com/stranske/Workflows/commit/c38cdd6a0b27c60c9adf3d6ea3d2640084048d59))
* add issue-pr-context-assembly helper with token budget caps ([b0a0bc9](https://github.com/stranske/Workflows/commit/b0a0bc9eb5665d3013640157ccdd435eaf73e7bb))
* add path-classifier action ([#2000](https://github.com/stranske/Workflows/issues/2000)) ([c914b9a](https://github.com/stranske/Workflows/commit/c914b9ae05583862a9dcfad5982b4a754889852d))
* add release-please for automated releases ([#2408](https://github.com/stranske/Workflows/issues/2408)) ([4e380d1](https://github.com/stranske/Workflows/commit/4e380d18ed1825156ed6a308a5de3547f3ea47f2))
* add reusable-ci-scope helper for changed-input scenario selection ([6f8c388](https://github.com/stranske/Workflows/commit/6f8c388ef96a8275e101ac71d220dedcb10fe740))
* add Semgrep CE security scan (health-52-semgrep.yml) ([#2375](https://github.com/stranske/Workflows/issues/2375)) ([165f019](https://github.com/stranske/Workflows/commit/165f019bcc2bb4855dac00a7b39681ea3517f6c3))
* add shared runner library for prompt assembly + dispatch debounce ([#2024](https://github.com/stranske/Workflows/issues/2024)) ([cd18b3e](https://github.com/stranske/Workflows/commit/cd18b3e761d6483ec96a1d05a17b4712e5bb0ae3))
* add shared verifier config module ([#2038](https://github.com/stranske/Workflows/issues/2038)) ([7952540](https://github.com/stranske/Workflows/commit/7952540763fe342531e91b73eec1aea25eb28cde))
* add state-fingerprint shared helper for unchanged-state skip ([#1998](https://github.com/stranske/Workflows/issues/1998)) ([ac4b539](https://github.com/stranske/Workflows/commit/ac4b539c324c54ee8b53b0b57be389ee700413da))
* add sync-tracker-state shared library ([7e0c7ee](https://github.com/stranske/Workflows/commit/7e0c7eea16fe30b52124d75c86402616f747e242))
* add sync-tracker-state shared library ([89af857](https://github.com/stranske/Workflows/commit/89af8579f88c3ff7522780eb0ac85caf15d6f8d8))
* **agents:** add Cursor as a keepalive coding agent ([#2317](https://github.com/stranske/Workflows/issues/2317)) ([c505126](https://github.com/stranske/Workflows/commit/c50512601f8511951f2f8cb6549f8f33c94ec3b1))
* **agents:** add Gemini as a keepalive coding agent ([37aa314](https://github.com/stranske/Workflows/commit/37aa31432df0343c898056177c1d0be719ea4046))
* **agents:** wire agent:cursor into the autofix loop (Phase 1b) ([#2321](https://github.com/stranske/Workflows/issues/2321)) ([dbd9985](https://github.com/stranske/Workflows/commit/dbd998579752c0e06f4a429c418969c25430543e))
* **baseline-kit:** JSON/API response snapshot helper (api-snapshot modality) ([#2207](https://github.com/stranske/Workflows/issues/2207)) ([ea8ab51](https://github.com/stranske/Workflows/commit/ea8ab51fe05adb11087c29d0c669814ee50c39c9))
* **ci:** add maint-48 monthly docs-drift audit (seeds a scoped lane-actionable issue) ([#2367](https://github.com/stranske/Workflows/issues/2367)) ([d802198](https://github.com/stranske/Workflows/commit/d802198778bbfecf87904dbf1b4f079cf535959c))
* **ci:** add OpenSSF Scorecard report-only workflow ([#2376](https://github.com/stranske/Workflows/issues/2376)) ([#2377](https://github.com/stranske/Workflows/issues/2377)) ([d901069](https://github.com/stranske/Workflows/commit/d901069f322190b50a2b13540f539baadb267dc2))
* **ci:** add reusable cross-repo smoke workflow ([#2378](https://github.com/stranske/Workflows/issues/2378)) ([036af6c](https://github.com/stranske/Workflows/commit/036af6c05ac4d2f70e87bbd55c3cbaf2e8720220))
* extract auto-pilot transition logic ([#2051](https://github.com/stranske/Workflows/issues/2051)) ([a7bea98](https://github.com/stranske/Workflows/commit/a7bea98803b51d5354f6aac1111c71c5c0373ec7))
* **keepalive:** enforce pause/needs-human guardrails in the loop + level-based sweep ([#2267](https://github.com/stranske/Workflows/issues/2267)) ([#2283](https://github.com/stranske/Workflows/issues/2283)) ([b27df78](https://github.com/stranske/Workflows/commit/b27df78d2b5f28b833f1feefacd91a49d6d5ffeb))
* **maint:** automate fresh-consumer bootstrap GitHub-settings toggles ([#2170](https://github.com/stranske/Workflows/issues/2170)) ([#2171](https://github.com/stranske/Workflows/issues/2171)) ([31cd968](https://github.com/stranske/Workflows/commit/31cd968f3afaf9dc5d72de35afc59ce5b5fff36f))
* register stranske/learning-management-system as first-party consumer ([#2156](https://github.com/stranske/Workflows/issues/2156)) ([a0354c3](https://github.com/stranske/Workflows/commit/a0354c32b35a7c8650a0c5a68cd6775560a794d5))
* **repo-review:** cycle-bind blanket approvals (stale-feedback guard) ([#2272](https://github.com/stranske/Workflows/issues/2272) core) ([#2285](https://github.com/stranske/Workflows/issues/2285)) ([d2488e5](https://github.com/stranske/Workflows/commit/d2488e56fd4cb6838155c05453c6892d300f528b))
* **test:** add bot comment handler fixture coverage ([#2047](https://github.com/stranske/Workflows/issues/2047)) ([9bea92b](https://github.com/stranske/Workflows/commit/9bea92b2a0820719f459e751a448736a1e264704))
* **test:** add contract fixtures for reusable-10-ci-python inputs and artifacts ([#2055](https://github.com/stranske/Workflows/issues/2055)) ([63dc635](https://github.com/stranske/Workflows/commit/63dc635bdd6f9efdcfa44b7f790838004157119b))
* **test:** add fixture coverage for maint-50 tool-version parsing ([#2054](https://github.com/stranske/Workflows/issues/2054)) ([7364038](https://github.com/stranske/Workflows/commit/7364038c84ca597d9d0c8d068e926ba77bc651fd))
* **test:** add issue intake import fixtures ([#2053](https://github.com/stranske/Workflows/issues/2053)) ([6f96675](https://github.com/stranske/Workflows/commit/6f966752317b523305d36dbc3422353852cbef78))
* validate agent registry capacity blocks ([#2353](https://github.com/stranske/Workflows/issues/2353)) ([7d01d66](https://github.com/stranske/Workflows/commit/7d01d669128891cc3257da98e0098752b8a3dd80))
* wire agent-event-eligibility into 8 event-no-op-gate workflows ([#2003](https://github.com/stranske/Workflows/issues/2003)) ([6132c28](https://github.com/stranske/Workflows/commit/6132c28b6a9daef62e4a36f5abda716b1be67b48))
* wire artifact-cache into workflows ([#2042](https://github.com/stranske/Workflows/issues/2042)) ([ba538b0](https://github.com/stranske/Workflows/commit/ba538b0ef3c6f5a323c2fc8ff1ce633b1de25a71))
* wire issue-pr-context-assembly into 5 workflows ([#2026](https://github.com/stranske/Workflows/issues/2026)) ([fdb4c0f](https://github.com/stranske/Workflows/commit/fdb4c0f7ba1b54b7965212c3d27796a8bd640e99))
* wire path-classifier into 4 first-party CI gate workflows (Workflows-side) ([#2001](https://github.com/stranske/Workflows/issues/2001)) ([0e0674d](https://github.com/stranske/Workflows/commit/0e0674d28914e6aab3b434619a8a1d9eecdce149))
* wire reusable-ci-scope into 4 reusable-CI workflows ([#2043](https://github.com/stranske/Workflows/issues/2043)) ([c5c29ac](https://github.com/stranske/Workflows/commit/c5c29acf03a96b7f81ed5919b5d646d33f52e929))
* wire runner library into workflows ([#2027](https://github.com/stranske/Workflows/issues/2027)) ([f12a97b](https://github.com/stranske/Workflows/commit/f12a97b1bbbe684b20eb07c892100b63ce4e38b0))
* wire shared verifier config ([#2041](https://github.com/stranske/Workflows/issues/2041)) ([6bfb733](https://github.com/stranske/Workflows/commit/6bfb733d277a8132c5f1b2b98a77740c2906400e))
* wire state-fingerprint into 6 unchanged-state-skip workflows ([#2002](https://github.com/stranske/Workflows/issues/2002)) ([98f18b8](https://github.com/stranske/Workflows/commit/98f18b8cb57e94ee34ed9a00344a1e3d8a02abd2))
* wire sync-tracker-state library into sync workflows ([#2025](https://github.com/stranske/Workflows/issues/2025)) ([129cfc0](https://github.com/stranske/Workflows/commit/129cfc00ee80ee14ca0860e7fe1a573435653ebc))


### Bug Fixes

* add artifact cache consumer template ([f870067](https://github.com/stranske/Workflows/commit/f87006724d2e6f588038d315f4d3ea23bf00c16d))
* add artifact cache consumer template ([ada487e](https://github.com/stranske/Workflows/commit/ada487ed1410dc7a0fcb395186504cf08971880b))
* address Collab Admin sync review blockers ([8ac4b6f](https://github.com/stranske/Workflows/commit/8ac4b6f73d03ff7d98bd126c20e52e574c38a946))
* address consumer sync review feedback ([9c68799](https://github.com/stranske/Workflows/commit/9c687996e48384e41529dbffb25ac37d0d14f63c))
* address current sync review blockers ([d9a92a4](https://github.com/stranske/Workflows/commit/d9a92a4ff0545eff99b7bf7aada93c6cfbbfaea6))
* address current sync review blockers ([38d53d3](https://github.com/stranske/Workflows/commit/38d53d35018cab2c6352ce5910ec0d2514b45f55))
* address final sync review debt ([#2069](https://github.com/stranske/Workflows/issues/2069)) ([b944e1c](https://github.com/stranske/Workflows/commit/b944e1c6ae70e10fbc612d543957e524b09785fc))
* address refreshed sync review blockers ([#1945](https://github.com/stranske/Workflows/issues/1945)) ([f896bcb](https://github.com/stranske/Workflows/commit/f896bcbf71356eb95128062f53c1a8ccd7bae9d5))
* address replacement sync review blockers ([#2060](https://github.com/stranske/Workflows/issues/2060)) ([e09cfbb](https://github.com/stranske/Workflows/commit/e09cfbb411eabab32448e148ba491675d40e0f22))
* address replacement sync review debt ([3990dcb](https://github.com/stranske/Workflows/commit/3990dcbc47af3ddf1528d69373776744e8cf880c))
* address replacement sync review debt ([12c598a](https://github.com/stranske/Workflows/commit/12c598ad5be15b7e08da0eb44182978e8d0cf87a))
* address sync helper review debt ([50ad3bc](https://github.com/stranske/Workflows/commit/50ad3bca0d53b081e743f2603444ed2888d692e6))
* address sync helper review debt ([45e0058](https://github.com/stranske/Workflows/commit/45e00580ea8e59626e59dea71b0a41bb84959512))
* address sync review automation debt ([#2062](https://github.com/stranske/Workflows/issues/2062)) ([1339094](https://github.com/stranske/Workflows/commit/1339094087e2552adb4be8fc19391a65f6a6dc25))
* address sync review blockers ([#2058](https://github.com/stranske/Workflows/issues/2058)) ([2f3ae1d](https://github.com/stranske/Workflows/commit/2f3ae1dfdacf716ca9d39be9cc05160190765bf0))
* address sync review blockers ([#2059](https://github.com/stranske/Workflows/issues/2059)) ([8b12c11](https://github.com/stranske/Workflows/commit/8b12c11376e4c87f0f3def88c8b34c302d5c4b5a))
* address sync review feedback ([a3b2043](https://github.com/stranske/Workflows/commit/a3b2043b02fb08f2c1dc60f62ff168ea2509cf5e))
* address sync review feedback ([c8253fb](https://github.com/stranske/Workflows/commit/c8253fbc3e10f8a3a74e1b79dce7dd05b54caf80))
* address sync review feedback ([b975c90](https://github.com/stranske/Workflows/commit/b975c900bcb4fa40d9ab04ad6cf78485f7933469))
* address sync review follow-ups ([#2119](https://github.com/stranske/Workflows/issues/2119)) ([f3098b7](https://github.com/stranske/Workflows/commit/f3098b759f619007b4850f52956ef7525273f651))
* address sync review followups ([#2063](https://github.com/stranske/Workflows/issues/2063)) ([be246c1](https://github.com/stranske/Workflows/commit/be246c17ba7041107c4a0fc5c4cf6e6ccaf46505))
* address sync review helper feedback ([#2040](https://github.com/stranske/Workflows/issues/2040)) ([5f2cdce](https://github.com/stranske/Workflows/commit/5f2cdcefbc90142e95a564351f84900315915214))
* address sync review rerun blockers ([598469d](https://github.com/stranske/Workflows/commit/598469d200e8498c131c169d7d319abeaa2c4036))
* address sync review rerun blockers ([186176a](https://github.com/stranske/Workflows/commit/186176ae9398873d41e1bc1781aade98b93ccfbc))
* address sync review source blockers ([#1940](https://github.com/stranske/Workflows/issues/1940)) ([3546ba5](https://github.com/stranske/Workflows/commit/3546ba58036e097e10202e05d49ac20ca6d860d5))
* address sync review source context regressions ([#1957](https://github.com/stranske/Workflows/issues/1957)) ([aae9aaf](https://github.com/stranske/Workflows/commit/aae9aaf0f5abb9041cdf29cd628d89bc53addd73))
* address sync source review blockers ([#1941](https://github.com/stranske/Workflows/issues/1941)) ([e8b35a3](https://github.com/stranske/Workflows/commit/e8b35a3c9216220c2f00dd01de6803798c9785f8))
* align autofix tool pin ownership ([#1971](https://github.com/stranske/Workflows/issues/1971)) ([f185e71](https://github.com/stranske/Workflows/commit/f185e71e4672169088c37a5a16132587045a21ba))
* align weekly metrics review contracts ([31af196](https://github.com/stranske/Workflows/commit/31af196c0530471372ed3ce6c5740caba0bf40fb))
* allow post ci summary path execution ([a03c6ff](https://github.com/stranske/Workflows/commit/a03c6ff48a237a1725df2f34ed0a44d978e70e41))
* allow post ci summary path execution ([5e0c177](https://github.com/stranske/Workflows/commit/5e0c177293ff5e0e67f28a8a96e34b512bd2952f))
* **app-baseline-kit:** ship PEP 561 py.typed marker ([#2204](https://github.com/stranske/Workflows/issues/2204)) ([13f9488](https://github.com/stranske/Workflows/commit/13f94883220bbfb0ca69a4666fb44a49e0ae8172))
* **autofix:** remove invalid workflow_job trigger from consumer template ([#2111](https://github.com/stranske/Workflows/issues/2111)) ([9c0b8fe](https://github.com/stranske/Workflows/commit/9c0b8fe56a3ae867ab8b704675ed1c6f4e683a56))
* avoid packaged test submodule masking ([29b5a38](https://github.com/stranske/Workflows/commit/29b5a38c8206e6de9b2f054744252ef885ad61c2))
* **backplane:** conformance gate skips on missing run envelope ([a16f3c4](https://github.com/stranske/Workflows/commit/a16f3c41e0ce8d22a42711c0dbf7a757599411db))
* bound coverage guard artifact discovery ([#2166](https://github.com/stranske/Workflows/issues/2166)) ([f264f8f](https://github.com/stranske/Workflows/commit/f264f8f4d2e56d46597f6eb9d404ff8153108476))
* bump claude code review action ([#2084](https://github.com/stranske/Workflows/issues/2084)) ([3365ea9](https://github.com/stranske/Workflows/commit/3365ea99cf254fdbe7ec244041a32209cbf42dd9))
* bump claude code review action ([#2147](https://github.com/stranske/Workflows/issues/2147)) ([8748c0b](https://github.com/stranske/Workflows/commit/8748c0b2c7e5854627469cc9073bae160c596fc7))
* bump Codex CLI for gpt-5.5 runs ([e84cd3d](https://github.com/stranske/Workflows/commit/e84cd3dbfc1af85333e6956c4b1f8186f0b7dafa))
* bump shared consumer workflow actions ([#2146](https://github.com/stranske/Workflows/issues/2146)) ([42b3291](https://github.com/stranske/Workflows/commit/42b3291c7a2f2d4b42c7e86116f319ca7d758170))
* bump shared llm dependency pins ([#2149](https://github.com/stranske/Workflows/issues/2149)) ([a450c06](https://github.com/stranske/Workflows/commit/a450c067ee36f630e3c12f45f932ea1cabea9cfc))
* bump synced Claude Code action pin ([#1970](https://github.com/stranske/Workflows/issues/1970)) ([05403e0](https://github.com/stranske/Workflows/commit/05403e0d20069547296171cad4951f8a9b815c1c))
* bump workflow llm anthropic pin ([#2061](https://github.com/stranske/Workflows/issues/2061)) ([7305a59](https://github.com/stranske/Workflows/commit/7305a59b70c54dc97b06bf328e5dd5a6a807e318))
* carry forward sync review followups ([#2117](https://github.com/stranske/Workflows/issues/2117)) ([aa5fca7](https://github.com/stranske/Workflows/commit/aa5fca74c8cf97d74d6847359c580925402f1080))
* cast ci triage llm clients ([#2439](https://github.com/stranske/Workflows/issues/2439)) ([0619452](https://github.com/stranske/Workflows/commit/061945267375b07e3af048440ee9bd1802a825d1))
* centralize checklist placeholder handling ([75c8462](https://github.com/stranske/Workflows/commit/75c8462e543d885f5a398a6d2e47d0767dd61018))
* clarify embedding provider import errors ([4f80749](https://github.com/stranske/Workflows/commit/4f80749627cee044886040427f6f0b1a6a1dbd8a))
* clear stale human blockers on keepalive success ([b01968e](https://github.com/stranske/Workflows/commit/b01968e878c83c83c949e894de5c64c0b4bfb48b))
* close remaining sync review debt ([#2065](https://github.com/stranske/Workflows/issues/2065)) ([bbb552d](https://github.com/stranske/Workflows/commit/bbb552da057ae61d4473d43c4e9305cbed1aabf2))
* collect priority weekly artifacts from producers ([#1946](https://github.com/stranske/Workflows/issues/1946)) ([559c763](https://github.com/stranske/Workflows/commit/559c76326138b8e3fc9720d212747bbe2556ea3f))
* complete metrics NDJSON parser consolidation ([7d1021d](https://github.com/stranske/Workflows/commit/7d1021db9485662bc1bec8db77a43a4229f7773a))
* consolidate 4 local _read_ndjson copies to canonical ndjson_parser ([#2340](https://github.com/stranske/Workflows/issues/2340)) ([c850cbf](https://github.com/stranske/Workflows/commit/c850cbf57ac1f2fa6808cc2ba54c0fa3823523d8))
* count LangSmith trace URL coverage ([#2124](https://github.com/stranske/Workflows/issues/2124)) ([a616da4](https://github.com/stranske/Workflows/commit/a616da4b1f32ae745f1fc2e12da7c7f4cabf5960))
* **cursor:** default cursor-agent to --model auto (stop gpt-5.5 Max API burn) ([#2381](https://github.com/stranske/Workflows/issues/2381)) ([4afc44f](https://github.com/stranske/Workflows/commit/4afc44f33f046597179d66097473897bc05d732f))
* **deps:** regenerate stale requirements.lock + reconcile pytest pin ([#2404](https://github.com/stranske/Workflows/issues/2404)) ([4e5f6fa](https://github.com/stranske/Workflows/commit/4e5f6fa38b5a6dc56656b5b1079d97229b549ad8))
* detect workflow sync feedback context ([#2032](https://github.com/stranske/Workflows/issues/2032)) ([8226332](https://github.com/stranske/Workflows/commit/8226332fd9e28145d7c2440ec3a464357a3901f4))
* dispose draft keepalive PRs ([42dcbe8](https://github.com/stranske/Workflows/commit/42dcbe8341656e395a224af981a22d19feb5f50f))
* dispose draft keepalive PRs ([7b0d88b](https://github.com/stranske/Workflows/commit/7b0d88bf8097cf85faf58f62ce3fc123a6f945b3))
* **docs:** register agents-keepalive-sweep.yml in workflow inventories + EXPECTED_NAMES ([#2286](https://github.com/stranske/Workflows/issues/2286)) ([c22c889](https://github.com/stranske/Workflows/commit/c22c889a637275fb101de7bceee332b0e2490100))
* drop placeholder checklist rows ([f6cea45](https://github.com/stranske/Workflows/commit/f6cea4550208687bf62561c35d186840f09b7e82))
* enforce Health 74 template drift guard ([#2358](https://github.com/stranske/Workflows/issues/2358)) ([88d7850](https://github.com/stranske/Workflows/commit/88d785032302e8cc663cd096f5bea47a85f403b7)), closes [#2344](https://github.com/stranske/Workflows/issues/2344)
* fall back to assembled claude prompt path ([#2067](https://github.com/stranske/Workflows/issues/2067)) ([84e7196](https://github.com/stranske/Workflows/commit/84e71963921e3e703f7e07fb90e991f7a3a6b205))
* finaliseSkip writes skip-count marker comment (issue [#2325](https://github.com/stranske/Workflows/issues/2325)) ([#2332](https://github.com/stranske/Workflows/issues/2332)) ([b5a326b](https://github.com/stranske/Workflows/commit/b5a326b0516f3c3b6b3773406208f2c5698143d9))
* group runtime dependency bumps ([7c07a3a](https://github.com/stranske/Workflows/commit/7c07a3ada881a542e10d94247013975f4889a854))
* group workflow llm dependency pins ([#2083](https://github.com/stranske/Workflows/issues/2083)) ([c6f2c49](https://github.com/stranske/Workflows/commit/c6f2c49d13a000bc69b9f7015ce80566cddc083b))
* **guard:** allow Wave 0 deprecated-workflow removals through Health 45 guard ([#2007](https://github.com/stranske/Workflows/issues/2007)) ([9a87e88](https://github.com/stranske/Workflows/commit/9a87e88315550c8f246817bb77e665f6d6c9d267))
* harden issue PR context marker decoding ([fd74ac9](https://github.com/stranske/Workflows/commit/fd74ac90fc51c23d4df0b7666622c6ac2688dbcb))
* harden pytest config discovery ([#2227](https://github.com/stranske/Workflows/issues/2227)) ([2a89714](https://github.com/stranske/Workflows/commit/2a89714b84903864def14a373de040147089c63d))
* harden pytest config pythonpath detection ([#2231](https://github.com/stranske/Workflows/issues/2231)) ([60ddb56](https://github.com/stranske/Workflows/commit/60ddb5615a7f1eabce1c5a52e3d0ee6df96ce1c3))
* harden sync review context storage ([3ec58b7](https://github.com/stranske/Workflows/commit/3ec58b79c2d54b0c3c13b9ba64ddc05fb541af17))
* harden sync review source fixes ([3156439](https://github.com/stranske/Workflows/commit/3156439a64571bde3e8a9ba655fb2b00b92a0849))
* harden synced dependency tooling ([08efd8a](https://github.com/stranske/Workflows/commit/08efd8ad97f9040a2db12c9167fda66648e30693))
* harden synced metrics parser ([5646eec](https://github.com/stranske/Workflows/commit/5646eec72d8a26c1bb053d602c977153c74cfadc))
* harden synced metrics parser ([4590511](https://github.com/stranske/Workflows/commit/459051114fd11b1a930ea04d0344e69dbad7f359))
* harden synced post-ci helpers ([#2433](https://github.com/stranske/Workflows/issues/2433)) ([adcfb62](https://github.com/stranske/Workflows/commit/adcfb6297a1243e1282eefc107e86fe2c3fe8a32))
* harden synced runner helpers ([#2044](https://github.com/stranske/Workflows/issues/2044)) ([2e359bb](https://github.com/stranske/Workflows/commit/2e359bbf806cd2871d608dc10475e3b2d2d81dcb))
* harden tracker matching and eligibility checkout ([#2121](https://github.com/stranske/Workflows/issues/2121)) ([40d5594](https://github.com/stranske/Workflows/commit/40d5594478a15aaa02c86d80d17ab5a243b0a7c6))
* **health-74:** re-baseline 7 stale template-drift allowlist entries ([#2397](https://github.com/stranske/Workflows/issues/2397)) ([f6378d5](https://github.com/stranske/Workflows/commit/f6378d53a36192ee1a17c9588be7c67a5b5df18c))
* ignore test helper modules in dependency sync ([#2221](https://github.com/stranske/Workflows/issues/2221)) ([221a83f](https://github.com/stranske/Workflows/commit/221a83f7799169d25da52aff4e26b1c82b103bd4))
* include manifest path in contract load errors ([#2218](https://github.com/stranske/Workflows/issues/2218)) ([0833781](https://github.com/stranske/Workflows/commit/083378150435ce77df939ce9d3a5274029084ccf))
* infer agent from branch before falling back to default ([91fda11](https://github.com/stranske/Workflows/commit/91fda1154140ed40fc5d195fe4c1e406e5263e72))
* **integration:** sync pytest template pin ([#2432](https://github.com/stranske/Workflows/issues/2432)) ([c9890a4](https://github.com/stranske/Workflows/commit/c9890a41ccd38bb89c0bdd3bf776c77d6f707d20))
* **issue-pr-context:** floor token estimate at chars/4 to honor budget on compressible inputs ([#2035](https://github.com/stranske/Workflows/issues/2035)) ([14712a7](https://github.com/stranske/Workflows/commit/14712a74486e8cc0325e7a818896dd75b32865ec))
* keep autofix pins out of template sync ([4a242d0](https://github.com/stranske/Workflows/commit/4a242d0dee51ed00e3a271e3441af475ffbb0597))
* keep dev tool sync pins exact ([#2438](https://github.com/stranske/Workflows/issues/2438)) ([2e6a216](https://github.com/stranske/Workflows/commit/2e6a216df056fddbea5fbb91171288137485fb4c))
* keep OpenAI embedding api key runtime-compatible ([d6671de](https://github.com/stranske/Workflows/commit/d6671de8acc0e2116ff750242503d71abeed5e5f))
* keep OpenAI embedding api key runtime-compatible ([ed2b6d1](https://github.com/stranske/Workflows/commit/ed2b6d12b00eb2ba419ca562744195e03132f44b))
* keep OpenAI embedding key typed ([dac84c9](https://github.com/stranske/Workflows/commit/dac84c9ea5fb5a3269de9ce10caa134d16f57886))
* keep packaged test helper detection ([f375fd1](https://github.com/stranske/Workflows/commit/f375fd1c92f6cb0569f4c793dd1885eb49e698f2))
* keep synced metrics script self-contained ([6456318](https://github.com/stranske/Workflows/commit/6456318693452d93e6e4be49edb4f82ba62e883a))
* keep synced metrics script self-contained ([ca668dd](https://github.com/stranske/Workflows/commit/ca668dd1d60b54742ef3a94edfa96b7ef857e648))
* keepalive no-checklist handling + state-fingerprint 401/403 fallback ([#2010](https://github.com/stranske/Workflows/issues/2010)) ([3e95db2](https://github.com/stranske/Workflows/commit/3e95db222c008dacb5eedb7f74d5c6c288bf494b))
* **keepalive:** bound completed run-cap lookback ([#2322](https://github.com/stranske/Workflows/issues/2322)) ([0af9af7](https://github.com/stranske/Workflows/commit/0af9af7babd27ce1c5e3664149f610b83f9e12f6))
* **keepalive:** honor dry-run for post-work mutations ([#2269](https://github.com/stranske/Workflows/issues/2269)) ([#2293](https://github.com/stranske/Workflows/issues/2293)) ([d82b31b](https://github.com/stranske/Workflows/commit/d82b31b2a72d33635fda5c9f456f2decd8c78dff))
* **keepalive:** normaliseConfig preserves verifier_agent / progress_review_threshold / complete_gate_failure_rounds ([#2329](https://github.com/stranske/Workflows/issues/2329)) ([72e7551](https://github.com/stranske/Workflows/commit/72e75514601b68e2e8c7105c987d31da8bc5db4c))
* **langsmith:** stop zero-signal dashboard churn ([#2273](https://github.com/stranske/Workflows/issues/2273)) ([f5fcb08](https://github.com/stranske/Workflows/commit/f5fcb088dbca9cadd5ac0292e8b1dcfc0fc10ee0))
* **maint-65:** add idempotent label docs sync tests ([#1992](https://github.com/stranske/Workflows/issues/1992)) ([d5fd721](https://github.com/stranske/Workflows/commit/d5fd721f4039f5c4222cf03167d6db358560a3cc))
* **maint-69:** open ops issue on sync failure ([#1977](https://github.com/stranske/Workflows/issues/1977)) ([256b29c](https://github.com/stranske/Workflows/commit/256b29ca07a2b8fd6f566f55097eabb674457f5b))
* **maint:** use published action versions in bootstrap workflow ([edf3125](https://github.com/stranske/Workflows/commit/edf3125455a1241f22f19042d43f2944144920f1))
* narrow workflow sync acceptance markers ([68841e0](https://github.com/stranske/Workflows/commit/68841e01bead5fe8d60e9fb4270b8865cb9def5f))
* narrow workflow sync acceptance markers ([01a009b](https://github.com/stranske/Workflows/commit/01a009b5d156fa17216d00d616909020fe69299e))
* pass OpenAI embeddings api key as SecretStr ([7761664](https://github.com/stranske/Workflows/commit/77616646727b5ff8a96e3ce74a8f19ecaff71502))
* pass OpenAI embeddings api key as SecretStr ([aa6f19a](https://github.com/stranske/Workflows/commit/aa6f19a0022e396aa2131cc4a78d77dcbfe320f6))
* pass OpenAI embeddings api key as string ([#2255](https://github.com/stranske/Workflows/issues/2255)) ([ee3ef5a](https://github.com/stranske/Workflows/commit/ee3ef5a07526baae974431e9fd40ad4a32895ed9))
* pass OpenAI embeddings api key correctly ([#2253](https://github.com/stranske/Workflows/issues/2253)) ([220e4d5](https://github.com/stranske/Workflows/commit/220e4d503270402f9ab647f40359b9ea770308d9))
* pass PR number to fingerprint persistence ([8daf535](https://github.com/stranske/Workflows/commit/8daf535b83dba502dfd0a290417f4856456bb536))
* pin reusable ci workflows checkout ref ([#2068](https://github.com/stranske/Workflows/issues/2068)) ([1495e2d](https://github.com/stranske/Workflows/commit/1495e2d71e292708d5b41da7cb6cec4f8f806ebd))
* prefer gpt-5.5 for chatgpt codex runs ([#2239](https://github.com/stranske/Workflows/issues/2239)) ([b88c06d](https://github.com/stranske/Workflows/commit/b88c06d19ecf49c441a01560aae61fe10a679b50))
* preserve label-only tracker matching ([#2120](https://github.com/stranske/Workflows/issues/2120)) ([f5e74e0](https://github.com/stranske/Workflows/commit/f5e74e0f1cdf95e8d237d12cdc63bbf53f1f6439))
* preserve metrics after partial parse errors ([44d51b7](https://github.com/stranske/Workflows/commit/44d51b72f58af2242821fae89108ea2c8d4d2d2c))
* preserve metrics after partial parse errors ([088fd4f](https://github.com/stranske/Workflows/commit/088fd4f8bd40479ac83452833a7442a4e4f30eb8))
* read pytest pythonpath configs ([#2226](https://github.com/stranske/Workflows/issues/2226)) ([1889240](https://github.com/stranske/Workflows/commit/18892408ec48b75a020f49435add3abec4be57c0))
* refine packaged test module detection ([#2225](https://github.com/stranske/Workflows/issues/2225)) ([d0a03fc](https://github.com/stranske/Workflows/commit/d0a03fccf2d7417ee2f6dd1179b0ad9cf42a39c1))
* refine test helper dependency detection ([#2222](https://github.com/stranske/Workflows/issues/2222)) ([edca117](https://github.com/stranske/Workflows/commit/edca1176fcce7cbb661e8b639c6f891863d460af))
* require coverage artifacts for coverage guard run ([#2164](https://github.com/stranske/Workflows/issues/2164)) ([c3f0074](https://github.com/stranske/Workflows/commit/c3f00747347439f9bc6f023734df6f8b7aa682c9))
* require tracker identity markers ([#2050](https://github.com/stranske/Workflows/issues/2050)) ([b68d433](https://github.com/stranske/Workflows/commit/b68d433a1f21a6bf420d98ccfad0c650606febb8))
* resolve pythonpath review debt ([#2232](https://github.com/stranske/Workflows/issues/2232)) ([b5491d8](https://github.com/stranske/Workflows/commit/b5491d83a1ef746a37e085ac8a6a80dc2ad62949))
* resolve remaining sync review debt ([6d24b9a](https://github.com/stranske/Workflows/commit/6d24b9a0fd855df3bcec9c55b9fbcd5e26fce02f))
* resolve reusable CI helper checkouts to the pinned ref ([#2346](https://github.com/stranske/Workflows/issues/2346)) ([901210f](https://github.com/stranske/Workflows/commit/901210fe0b09dec38d43c0756cc34c0dd1235330))
* resolve sync helper review debt ([610531f](https://github.com/stranske/Workflows/commit/610531f9d9f2892d22ae5b67df31d05ab3435e98))
* resolve sync helper review debt ([b683275](https://github.com/stranske/Workflows/commit/b683275a9a32a1b8253fc620f9ed3c7584532322))
* resolve sync review followup markers ([c2065bd](https://github.com/stranske/Workflows/commit/c2065bdf597d9e9c08e3cb59a15cd88db4686443))
* resolve sync tracker review debt ([e863c86](https://github.com/stranske/Workflows/commit/e863c860e6d4fffdf2863adf489ae914ad6e3306))
* resolve sync tracker review debt ([bb4d1b9](https://github.com/stranske/Workflows/commit/bb4d1b95248c758f62874494bc115639ed1c7ea8))
* resolve synced API client review debt ([#2250](https://github.com/stranske/Workflows/issues/2250)) ([47cc9bb](https://github.com/stranske/Workflows/commit/47cc9bbc8365faa6f0c7869fd64c1e69a6eda20d))
* resolve synced review debt ([#2248](https://github.com/stranske/Workflows/issues/2248)) ([28ef54c](https://github.com/stranske/Workflows/commit/28ef54ccfac96ef4899536d18eb5b76f6563b29f))
* resolve synced script type hygiene ([551f804](https://github.com/stranske/Workflows/commit/551f804fa083ed5003866b4a391ded2379d05835))
* resolve synced typecheck and gate summary failures ([c989974](https://github.com/stranske/Workflows/commit/c989974d7f676d3acbb6ccaf0e667afa6aca0184))
* resolve WORKFLOWS_STEWARD from env or module location in round2_runner ([#2331](https://github.com/stranske/Workflows/issues/2331)) ([6f80da4](https://github.com/stranske/Workflows/commit/6f80da4f87b9ff818b8fbaa86cce36dbba243058))
* retain langsmith fleet rollup artifact ([#2424](https://github.com/stranske/Workflows/issues/2424)) ([4744865](https://github.com/stranske/Workflows/commit/4744865dd6e59bcbaf6e43dd8e4ae8e9b1c136ce))
* route lock-held instructions to skip in keepalive worker gate ([#2330](https://github.com/stranske/Workflows/issues/2330)) ([af245c2](https://github.com/stranske/Workflows/commit/af245c261bf995439400564d4fccb0c4e97c9f3f))
* sanitize auto-pilot LangSmith env exports ([#2125](https://github.com/stranske/Workflows/issues/2125)) ([93a6c29](https://github.com/stranske/Workflows/commit/93a6c29c9fec486356cf5dd0a01db40177708efd))
* satisfy reusable ci scope mypy ([66e29b2](https://github.com/stranske/Workflows/commit/66e29b2a304168c228987840175c7df26ad0c45f))
* satisfy reusable ci scope mypy ([06166d9](https://github.com/stranske/Workflows/commit/06166d9c0dd483d037c66304a4c5c7abbfb97776))
* satisfy sync criterion ruff lint ([72e3bb4](https://github.com/stranske/Workflows/commit/72e3bb479439dbdbe8cd015608f74b24e07aad9e))
* satisfy sync criterion ruff lint ([ec518ad](https://github.com/stranske/Workflows/commit/ec518adbf5e29242eb50617bbd7c96fb83a1b30c))
* **security:** harden dependency bot actor checks ([#2429](https://github.com/stranske/Workflows/issues/2429)) ([5025c34](https://github.com/stranske/Workflows/commit/5025c34e7da551f266a462c6b644822d98c046e4))
* **selftest:** treat skipped zero-scenario runs as a clean pass ([#2307](https://github.com/stranske/Workflows/issues/2307)) ([a2c839a](https://github.com/stranske/Workflows/commit/a2c839aa3e3541272cb988485fe6a7c3c70d853b))
* simplify embedding provider model support ([#2252](https://github.com/stranske/Workflows/issues/2252)) ([476290c](https://github.com/stranske/Workflows/commit/476290c36aed3e2138298ba6fcb571368eeeac08))
* size round-2 subprocess timeout to full multi-turn budget ([#2334](https://github.com/stranske/Workflows/issues/2334)) ([8eb8a86](https://github.com/stranske/Workflows/commit/8eb8a86f78937299d69cc95504a1973c6f57d58f)), closes [#2326](https://github.com/stranske/Workflows/issues/2326)
* skip trip-planner vendored node modules sync ([#1969](https://github.com/stranske/Workflows/issues/1969)) ([809ee94](https://github.com/stranske/Workflows/commit/809ee94a1e15f0f65008fd6b2c838c22cb75559a))
* spawn agent in new session and use killpg to terminate process group ([#2333](https://github.com/stranske/Workflows/issues/2333)) ([6e7d3ab](https://github.com/stranske/Workflows/commit/6e7d3ab4465a0bdad12a9e46e10d4f43321fa108))
* sync gate summary helper to consumers ([#2427](https://github.com/stranske/Workflows/issues/2427)) ([dc55958](https://github.com/stranske/Workflows/commit/dc55958f8d7dd9eae35af202193df0d24be23eb0))
* sync integration dev tool pins ([#2436](https://github.com/stranske/Workflows/issues/2436)) ([f1babd5](https://github.com/stranske/Workflows/commit/f1babd519099c6705513b7b057b4fb72be45c013))
* sync reference pack helper to consumers ([d157bc1](https://github.com/stranske/Workflows/commit/d157bc1d800b30bf9b0da3d2927da1176342ed70))
* sync reference pack helper to consumers ([d2051ad](https://github.com/stranske/Workflows/commit/d2051ad8b2f401a0d313668e25d9ab3435611d26))
* **sync:** keep Template create-only workflows current ([a4968aa](https://github.com/stranske/Workflows/commit/a4968aaf2fff456b333f4874cd94e3f8b796ffa1))
* **sync:** manage docs/SETUP_CHECKLIST.md via the consumer sync manifest ([#2168](https://github.com/stranske/Workflows/issues/2168)) ([6c539be](https://github.com/stranske/Workflows/commit/6c539bea3232ae494d4d23f623a46ee5331965ad))
* **sync:** retire legacy consumer orchestrator ([#2163](https://github.com/stranske/Workflows/issues/2163)) ([08607f6](https://github.com/stranske/Workflows/commit/08607f6553ee4b376326c59385f0164b9c6f20f1))
* **templates:** add error_classifier.js to sparse-checkout in 5 consumer workflows ([#2398](https://github.com/stranske/Workflows/issues/2398)) ([07e521b](https://github.com/stranske/Workflows/commit/07e521b5044e75c746fbee37c8fc354ff083ecaf))
* **template:** unblock consumer-repo bootstrap (default_workflow_permissions, ci.yml pull_request trigger, guard allowlist) ([#2157](https://github.com/stranske/Workflows/issues/2157)) ([fe0dbbb](https://github.com/stranske/Workflows/commit/fe0dbbbbb2378c1f1cf22640d24ede4531ee84f7))
* type ci triage llm client ([#2437](https://github.com/stranske/Workflows/issues/2437)) ([7267107](https://github.com/stranske/Workflows/commit/726710701c872f70fb6d5325816e7ec862089097))
* unblock app baseline kit typecheck ([#2215](https://github.com/stranske/Workflows/issues/2215)) ([b902b42](https://github.com/stranske/Workflows/commit/b902b42fb1c8f19fcd1312115f23807508bc90f5))
* unblock dev version sync freshness reporting ([#1974](https://github.com/stranske/Workflows/issues/1974)) ([f9dbb10](https://github.com/stranske/Workflows/commit/f9dbb105cb3a639f83224500489fb7eb93155a2c))
* unblock renovate workflow updates ([#2426](https://github.com/stranske/Workflows/issues/2426)) ([dc781a8](https://github.com/stranske/Workflows/commit/dc781a85f1c12baa089f264e7fb25ea06b690857))
* unblock sync template gate failures ([#2217](https://github.com/stranske/Workflows/issues/2217)) ([6c97b27](https://github.com/stranske/Workflows/commit/6c97b27fb653923bd430cdd0f35ffdc27d00d95f))
* use canonical setup checklist maintenance link ([#2216](https://github.com/stranske/Workflows/issues/2216)) ([e2f4fde](https://github.com/stranske/Workflows/commit/e2f4fde21ac787772c8e9f4f8e551498bc543ade))
* use local eligibility action in workflows ([#2116](https://github.com/stranske/Workflows/issues/2116)) ([c5924e6](https://github.com/stranske/Workflows/commit/c5924e6ede6ca3e151e5d24dd09bd3986d9d0483))
* **verifier:** floor verdict at CONCERNS when CI failed on merge commit ([#2271](https://github.com/stranske/Workflows/issues/2271)) ([ec5fd58](https://github.com/stranske/Workflows/commit/ec5fd5862013c03c29f16e36d91bee45807f690a))
* **verifier:** include retry classifier in sparse checkouts ([c5ae1f5](https://github.com/stranske/Workflows/commit/c5ae1f5f7370504f74ee475b197117cb1824c739))
* **verifier:** pass checked PR number to reusable run ([e44246e](https://github.com/stranske/Workflows/commit/e44246ec1cdcfdccaf8c5e28ef7f42b87dce0ad4))
* **workflows:** error_classifier.js in root sparse-checkouts (+ green up the two pre-existing CI failures) ([#2402](https://github.com/stranske/Workflows/issues/2402)) ([494a262](https://github.com/stranske/Workflows/commit/494a2620485b7c18b3b77be62e329bb8504825d6))

## [1.6.0](https://github.com/stranske/Workflows/compare/v1.5.0...v1.6.0) (2026-06-17)


### Features

* **#2336:** add agent-stub garbage collector (prune_agent_stubs.py + maint-84) ([#2339](https://github.com/stranske/Workflows/issues/2339)) ([e43b361](https://github.com/stranske/Workflows/commit/e43b36147923303e27daca30d13ff2f8a0dbf8a4))
* add agent-event-eligibility composite action ([8c7c215](https://github.com/stranske/Workflows/commit/8c7c215cc2a88605684e357d7a53443dc07dcb3a))
* add artifact-cache composite action ([154d5a2](https://github.com/stranske/Workflows/commit/154d5a2e45a4d5428f4545d448a0d7a23a25e1fe))
* add deterministic docs-drift detector (scripts/check_docs_drift.py) ([#2416](https://github.com/stranske/Workflows/issues/2416)) ([c38cdd6](https://github.com/stranske/Workflows/commit/c38cdd6a0b27c60c9adf3d6ea3d2640084048d59))
* add issue-pr-context-assembly helper with token budget caps ([b0a0bc9](https://github.com/stranske/Workflows/commit/b0a0bc9eb5665d3013640157ccdd435eaf73e7bb))
* add path-classifier action ([#2000](https://github.com/stranske/Workflows/issues/2000)) ([c914b9a](https://github.com/stranske/Workflows/commit/c914b9ae05583862a9dcfad5982b4a754889852d))
* add release-please for automated releases ([#2408](https://github.com/stranske/Workflows/issues/2408)) ([4e380d1](https://github.com/stranske/Workflows/commit/4e380d18ed1825156ed6a308a5de3547f3ea47f2))
* add reusable-ci-scope helper for changed-input scenario selection ([6f8c388](https://github.com/stranske/Workflows/commit/6f8c388ef96a8275e101ac71d220dedcb10fe740))
* add Semgrep CE security scan (health-52-semgrep.yml) ([#2375](https://github.com/stranske/Workflows/issues/2375)) ([165f019](https://github.com/stranske/Workflows/commit/165f019bcc2bb4855dac00a7b39681ea3517f6c3))
* add shared runner library for prompt assembly + dispatch debounce ([#2024](https://github.com/stranske/Workflows/issues/2024)) ([cd18b3e](https://github.com/stranske/Workflows/commit/cd18b3e761d6483ec96a1d05a17b4712e5bb0ae3))
* add shared verifier config module ([#2038](https://github.com/stranske/Workflows/issues/2038)) ([7952540](https://github.com/stranske/Workflows/commit/7952540763fe342531e91b73eec1aea25eb28cde))
* add state-fingerprint shared helper for unchanged-state skip ([#1998](https://github.com/stranske/Workflows/issues/1998)) ([ac4b539](https://github.com/stranske/Workflows/commit/ac4b539c324c54ee8b53b0b57be389ee700413da))
* add sync-tracker-state shared library ([7e0c7ee](https://github.com/stranske/Workflows/commit/7e0c7eea16fe30b52124d75c86402616f747e242))
* add sync-tracker-state shared library ([89af857](https://github.com/stranske/Workflows/commit/89af8579f88c3ff7522780eb0ac85caf15d6f8d8))
* **agents:** add Cursor as a keepalive coding agent ([#2317](https://github.com/stranske/Workflows/issues/2317)) ([c505126](https://github.com/stranske/Workflows/commit/c50512601f8511951f2f8cb6549f8f33c94ec3b1))
* **agents:** add Gemini as a keepalive coding agent ([37aa314](https://github.com/stranske/Workflows/commit/37aa31432df0343c898056177c1d0be719ea4046))
* **agents:** wire agent:cursor into the autofix loop (Phase 1b) ([#2321](https://github.com/stranske/Workflows/issues/2321)) ([dbd9985](https://github.com/stranske/Workflows/commit/dbd998579752c0e06f4a429c418969c25430543e))
* **baseline-kit:** JSON/API response snapshot helper (api-snapshot modality) ([#2207](https://github.com/stranske/Workflows/issues/2207)) ([ea8ab51](https://github.com/stranske/Workflows/commit/ea8ab51fe05adb11087c29d0c669814ee50c39c9))
* **ci:** add maint-48 monthly docs-drift audit (seeds a scoped lane-actionable issue) ([#2367](https://github.com/stranske/Workflows/issues/2367)) ([d802198](https://github.com/stranske/Workflows/commit/d802198778bbfecf87904dbf1b4f079cf535959c))
* **ci:** add OpenSSF Scorecard report-only workflow ([#2376](https://github.com/stranske/Workflows/issues/2376)) ([#2377](https://github.com/stranske/Workflows/issues/2377)) ([d901069](https://github.com/stranske/Workflows/commit/d901069f322190b50a2b13540f539baadb267dc2))
* **ci:** add reusable cross-repo smoke workflow ([#2378](https://github.com/stranske/Workflows/issues/2378)) ([036af6c](https://github.com/stranske/Workflows/commit/036af6c05ac4d2f70e87bbd55c3cbaf2e8720220))
* extract auto-pilot transition logic ([#2051](https://github.com/stranske/Workflows/issues/2051)) ([a7bea98](https://github.com/stranske/Workflows/commit/a7bea98803b51d5354f6aac1111c71c5c0373ec7))
* **keepalive:** enforce pause/needs-human guardrails in the loop + level-based sweep ([#2267](https://github.com/stranske/Workflows/issues/2267)) ([#2283](https://github.com/stranske/Workflows/issues/2283)) ([b27df78](https://github.com/stranske/Workflows/commit/b27df78d2b5f28b833f1feefacd91a49d6d5ffeb))
* **maint:** automate fresh-consumer bootstrap GitHub-settings toggles ([#2170](https://github.com/stranske/Workflows/issues/2170)) ([#2171](https://github.com/stranske/Workflows/issues/2171)) ([31cd968](https://github.com/stranske/Workflows/commit/31cd968f3afaf9dc5d72de35afc59ce5b5fff36f))
* register stranske/learning-management-system as first-party consumer ([#2156](https://github.com/stranske/Workflows/issues/2156)) ([a0354c3](https://github.com/stranske/Workflows/commit/a0354c32b35a7c8650a0c5a68cd6775560a794d5))
* **repo-review:** cycle-bind blanket approvals (stale-feedback guard) ([#2272](https://github.com/stranske/Workflows/issues/2272) core) ([#2285](https://github.com/stranske/Workflows/issues/2285)) ([d2488e5](https://github.com/stranske/Workflows/commit/d2488e56fd4cb6838155c05453c6892d300f528b))
* **test:** add bot comment handler fixture coverage ([#2047](https://github.com/stranske/Workflows/issues/2047)) ([9bea92b](https://github.com/stranske/Workflows/commit/9bea92b2a0820719f459e751a448736a1e264704))
* **test:** add contract fixtures for reusable-10-ci-python inputs and artifacts ([#2055](https://github.com/stranske/Workflows/issues/2055)) ([63dc635](https://github.com/stranske/Workflows/commit/63dc635bdd6f9efdcfa44b7f790838004157119b))
* **test:** add fixture coverage for maint-50 tool-version parsing ([#2054](https://github.com/stranske/Workflows/issues/2054)) ([7364038](https://github.com/stranske/Workflows/commit/7364038c84ca597d9d0c8d068e926ba77bc651fd))
* **test:** add issue intake import fixtures ([#2053](https://github.com/stranske/Workflows/issues/2053)) ([6f96675](https://github.com/stranske/Workflows/commit/6f966752317b523305d36dbc3422353852cbef78))
* validate agent registry capacity blocks ([#2353](https://github.com/stranske/Workflows/issues/2353)) ([7d01d66](https://github.com/stranske/Workflows/commit/7d01d669128891cc3257da98e0098752b8a3dd80))
* wire agent-event-eligibility into 8 event-no-op-gate workflows ([#2003](https://github.com/stranske/Workflows/issues/2003)) ([6132c28](https://github.com/stranske/Workflows/commit/6132c28b6a9daef62e4a36f5abda716b1be67b48))
* wire artifact-cache into workflows ([#2042](https://github.com/stranske/Workflows/issues/2042)) ([ba538b0](https://github.com/stranske/Workflows/commit/ba538b0ef3c6f5a323c2fc8ff1ce633b1de25a71))
* wire issue-pr-context-assembly into 5 workflows ([#2026](https://github.com/stranske/Workflows/issues/2026)) ([fdb4c0f](https://github.com/stranske/Workflows/commit/fdb4c0f7ba1b54b7965212c3d27796a8bd640e99))
* wire path-classifier into 4 first-party CI gate workflows (Workflows-side) ([#2001](https://github.com/stranske/Workflows/issues/2001)) ([0e0674d](https://github.com/stranske/Workflows/commit/0e0674d28914e6aab3b434619a8a1d9eecdce149))
* wire reusable-ci-scope into 4 reusable-CI workflows ([#2043](https://github.com/stranske/Workflows/issues/2043)) ([c5c29ac](https://github.com/stranske/Workflows/commit/c5c29acf03a96b7f81ed5919b5d646d33f52e929))
* wire runner library into workflows ([#2027](https://github.com/stranske/Workflows/issues/2027)) ([f12a97b](https://github.com/stranske/Workflows/commit/f12a97b1bbbe684b20eb07c892100b63ce4e38b0))
* wire shared verifier config ([#2041](https://github.com/stranske/Workflows/issues/2041)) ([6bfb733](https://github.com/stranske/Workflows/commit/6bfb733d277a8132c5f1b2b98a77740c2906400e))
* wire state-fingerprint into 6 unchanged-state-skip workflows ([#2002](https://github.com/stranske/Workflows/issues/2002)) ([98f18b8](https://github.com/stranske/Workflows/commit/98f18b8cb57e94ee34ed9a00344a1e3d8a02abd2))
* wire sync-tracker-state library into sync workflows ([#2025](https://github.com/stranske/Workflows/issues/2025)) ([129cfc0](https://github.com/stranske/Workflows/commit/129cfc00ee80ee14ca0860e7fe1a573435653ebc))


### Bug Fixes

* add artifact cache consumer template ([f870067](https://github.com/stranske/Workflows/commit/f87006724d2e6f588038d315f4d3ea23bf00c16d))
* add artifact cache consumer template ([ada487e](https://github.com/stranske/Workflows/commit/ada487ed1410dc7a0fcb395186504cf08971880b))
* address Collab Admin sync review blockers ([8ac4b6f](https://github.com/stranske/Workflows/commit/8ac4b6f73d03ff7d98bd126c20e52e574c38a946))
* address consumer sync review feedback ([9c68799](https://github.com/stranske/Workflows/commit/9c687996e48384e41529dbffb25ac37d0d14f63c))
* address current sync review blockers ([d9a92a4](https://github.com/stranske/Workflows/commit/d9a92a4ff0545eff99b7bf7aada93c6cfbbfaea6))
* address current sync review blockers ([38d53d3](https://github.com/stranske/Workflows/commit/38d53d35018cab2c6352ce5910ec0d2514b45f55))
* address final sync review debt ([#2069](https://github.com/stranske/Workflows/issues/2069)) ([b944e1c](https://github.com/stranske/Workflows/commit/b944e1c6ae70e10fbc612d543957e524b09785fc))
* address refreshed sync review blockers ([#1945](https://github.com/stranske/Workflows/issues/1945)) ([f896bcb](https://github.com/stranske/Workflows/commit/f896bcbf71356eb95128062f53c1a8ccd7bae9d5))
* address replacement sync review blockers ([#2060](https://github.com/stranske/Workflows/issues/2060)) ([e09cfbb](https://github.com/stranske/Workflows/commit/e09cfbb411eabab32448e148ba491675d40e0f22))
* address replacement sync review debt ([3990dcb](https://github.com/stranske/Workflows/commit/3990dcbc47af3ddf1528d69373776744e8cf880c))
* address replacement sync review debt ([12c598a](https://github.com/stranske/Workflows/commit/12c598ad5be15b7e08da0eb44182978e8d0cf87a))
* address sync helper review debt ([50ad3bc](https://github.com/stranske/Workflows/commit/50ad3bca0d53b081e743f2603444ed2888d692e6))
* address sync helper review debt ([45e0058](https://github.com/stranske/Workflows/commit/45e00580ea8e59626e59dea71b0a41bb84959512))
* address sync review automation debt ([#2062](https://github.com/stranske/Workflows/issues/2062)) ([1339094](https://github.com/stranske/Workflows/commit/1339094087e2552adb4be8fc19391a65f6a6dc25))
* address sync review blockers ([#2058](https://github.com/stranske/Workflows/issues/2058)) ([2f3ae1d](https://github.com/stranske/Workflows/commit/2f3ae1dfdacf716ca9d39be9cc05160190765bf0))
* address sync review blockers ([#2059](https://github.com/stranske/Workflows/issues/2059)) ([8b12c11](https://github.com/stranske/Workflows/commit/8b12c11376e4c87f0f3def88c8b34c302d5c4b5a))
* address sync review feedback ([a3b2043](https://github.com/stranske/Workflows/commit/a3b2043b02fb08f2c1dc60f62ff168ea2509cf5e))
* address sync review feedback ([c8253fb](https://github.com/stranske/Workflows/commit/c8253fbc3e10f8a3a74e1b79dce7dd05b54caf80))
* address sync review feedback ([b975c90](https://github.com/stranske/Workflows/commit/b975c900bcb4fa40d9ab04ad6cf78485f7933469))
* address sync review follow-ups ([#2119](https://github.com/stranske/Workflows/issues/2119)) ([f3098b7](https://github.com/stranske/Workflows/commit/f3098b759f619007b4850f52956ef7525273f651))
* address sync review followups ([#2063](https://github.com/stranske/Workflows/issues/2063)) ([be246c1](https://github.com/stranske/Workflows/commit/be246c17ba7041107c4a0fc5c4cf6e6ccaf46505))
* address sync review helper feedback ([#2040](https://github.com/stranske/Workflows/issues/2040)) ([5f2cdce](https://github.com/stranske/Workflows/commit/5f2cdcefbc90142e95a564351f84900315915214))
* address sync review rerun blockers ([598469d](https://github.com/stranske/Workflows/commit/598469d200e8498c131c169d7d319abeaa2c4036))
* address sync review rerun blockers ([186176a](https://github.com/stranske/Workflows/commit/186176ae9398873d41e1bc1781aade98b93ccfbc))
* address sync review source blockers ([#1940](https://github.com/stranske/Workflows/issues/1940)) ([3546ba5](https://github.com/stranske/Workflows/commit/3546ba58036e097e10202e05d49ac20ca6d860d5))
* address sync review source context regressions ([#1957](https://github.com/stranske/Workflows/issues/1957)) ([aae9aaf](https://github.com/stranske/Workflows/commit/aae9aaf0f5abb9041cdf29cd628d89bc53addd73))
* address sync source review blockers ([#1941](https://github.com/stranske/Workflows/issues/1941)) ([e8b35a3](https://github.com/stranske/Workflows/commit/e8b35a3c9216220c2f00dd01de6803798c9785f8))
* align autofix tool pin ownership ([#1971](https://github.com/stranske/Workflows/issues/1971)) ([f185e71](https://github.com/stranske/Workflows/commit/f185e71e4672169088c37a5a16132587045a21ba))
* align weekly metrics review contracts ([31af196](https://github.com/stranske/Workflows/commit/31af196c0530471372ed3ce6c5740caba0bf40fb))
* allow post ci summary path execution ([a03c6ff](https://github.com/stranske/Workflows/commit/a03c6ff48a237a1725df2f34ed0a44d978e70e41))
* allow post ci summary path execution ([5e0c177](https://github.com/stranske/Workflows/commit/5e0c177293ff5e0e67f28a8a96e34b512bd2952f))
* **app-baseline-kit:** ship PEP 561 py.typed marker ([#2204](https://github.com/stranske/Workflows/issues/2204)) ([13f9488](https://github.com/stranske/Workflows/commit/13f94883220bbfb0ca69a4666fb44a49e0ae8172))
* **autofix:** remove invalid workflow_job trigger from consumer template ([#2111](https://github.com/stranske/Workflows/issues/2111)) ([9c0b8fe](https://github.com/stranske/Workflows/commit/9c0b8fe56a3ae867ab8b704675ed1c6f4e683a56))
* avoid packaged test submodule masking ([29b5a38](https://github.com/stranske/Workflows/commit/29b5a38c8206e6de9b2f054744252ef885ad61c2))
* **backplane:** conformance gate skips on missing run envelope ([a16f3c4](https://github.com/stranske/Workflows/commit/a16f3c41e0ce8d22a42711c0dbf7a757599411db))
* bound coverage guard artifact discovery ([#2166](https://github.com/stranske/Workflows/issues/2166)) ([f264f8f](https://github.com/stranske/Workflows/commit/f264f8f4d2e56d46597f6eb9d404ff8153108476))
* bump claude code review action ([#2084](https://github.com/stranske/Workflows/issues/2084)) ([3365ea9](https://github.com/stranske/Workflows/commit/3365ea99cf254fdbe7ec244041a32209cbf42dd9))
* bump claude code review action ([#2147](https://github.com/stranske/Workflows/issues/2147)) ([8748c0b](https://github.com/stranske/Workflows/commit/8748c0b2c7e5854627469cc9073bae160c596fc7))
* bump Codex CLI for gpt-5.5 runs ([e84cd3d](https://github.com/stranske/Workflows/commit/e84cd3dbfc1af85333e6956c4b1f8186f0b7dafa))
* bump shared consumer workflow actions ([#2146](https://github.com/stranske/Workflows/issues/2146)) ([42b3291](https://github.com/stranske/Workflows/commit/42b3291c7a2f2d4b42c7e86116f319ca7d758170))
* bump shared llm dependency pins ([#2149](https://github.com/stranske/Workflows/issues/2149)) ([a450c06](https://github.com/stranske/Workflows/commit/a450c067ee36f630e3c12f45f932ea1cabea9cfc))
* bump synced Claude Code action pin ([#1970](https://github.com/stranske/Workflows/issues/1970)) ([05403e0](https://github.com/stranske/Workflows/commit/05403e0d20069547296171cad4951f8a9b815c1c))
* bump workflow llm anthropic pin ([#2061](https://github.com/stranske/Workflows/issues/2061)) ([7305a59](https://github.com/stranske/Workflows/commit/7305a59b70c54dc97b06bf328e5dd5a6a807e318))
* carry forward sync review followups ([#2117](https://github.com/stranske/Workflows/issues/2117)) ([aa5fca7](https://github.com/stranske/Workflows/commit/aa5fca74c8cf97d74d6847359c580925402f1080))
* cast ci triage llm clients ([#2439](https://github.com/stranske/Workflows/issues/2439)) ([0619452](https://github.com/stranske/Workflows/commit/061945267375b07e3af048440ee9bd1802a825d1))
* centralize checklist placeholder handling ([75c8462](https://github.com/stranske/Workflows/commit/75c8462e543d885f5a398a6d2e47d0767dd61018))
* clarify embedding provider import errors ([4f80749](https://github.com/stranske/Workflows/commit/4f80749627cee044886040427f6f0b1a6a1dbd8a))
* clear stale human blockers on keepalive success ([b01968e](https://github.com/stranske/Workflows/commit/b01968e878c83c83c949e894de5c64c0b4bfb48b))
* close remaining sync review debt ([#2065](https://github.com/stranske/Workflows/issues/2065)) ([bbb552d](https://github.com/stranske/Workflows/commit/bbb552da057ae61d4473d43c4e9305cbed1aabf2))
* collect priority weekly artifacts from producers ([#1946](https://github.com/stranske/Workflows/issues/1946)) ([559c763](https://github.com/stranske/Workflows/commit/559c76326138b8e3fc9720d212747bbe2556ea3f))
* complete metrics NDJSON parser consolidation ([7d1021d](https://github.com/stranske/Workflows/commit/7d1021db9485662bc1bec8db77a43a4229f7773a))
* consolidate 4 local _read_ndjson copies to canonical ndjson_parser ([#2340](https://github.com/stranske/Workflows/issues/2340)) ([c850cbf](https://github.com/stranske/Workflows/commit/c850cbf57ac1f2fa6808cc2ba54c0fa3823523d8))
* count LangSmith trace URL coverage ([#2124](https://github.com/stranske/Workflows/issues/2124)) ([a616da4](https://github.com/stranske/Workflows/commit/a616da4b1f32ae745f1fc2e12da7c7f4cabf5960))
* **cursor:** default cursor-agent to --model auto (stop gpt-5.5 Max API burn) ([#2381](https://github.com/stranske/Workflows/issues/2381)) ([4afc44f](https://github.com/stranske/Workflows/commit/4afc44f33f046597179d66097473897bc05d732f))
* **deps:** regenerate stale requirements.lock + reconcile pytest pin ([#2404](https://github.com/stranske/Workflows/issues/2404)) ([4e5f6fa](https://github.com/stranske/Workflows/commit/4e5f6fa38b5a6dc56656b5b1079d97229b549ad8))
* detect workflow sync feedback context ([#2032](https://github.com/stranske/Workflows/issues/2032)) ([8226332](https://github.com/stranske/Workflows/commit/8226332fd9e28145d7c2440ec3a464357a3901f4))
* dispose draft keepalive PRs ([42dcbe8](https://github.com/stranske/Workflows/commit/42dcbe8341656e395a224af981a22d19feb5f50f))
* dispose draft keepalive PRs ([7b0d88b](https://github.com/stranske/Workflows/commit/7b0d88bf8097cf85faf58f62ce3fc123a6f945b3))
* **docs:** register agents-keepalive-sweep.yml in workflow inventories + EXPECTED_NAMES ([#2286](https://github.com/stranske/Workflows/issues/2286)) ([c22c889](https://github.com/stranske/Workflows/commit/c22c889a637275fb101de7bceee332b0e2490100))
* drop placeholder checklist rows ([f6cea45](https://github.com/stranske/Workflows/commit/f6cea4550208687bf62561c35d186840f09b7e82))
* enforce Health 74 template drift guard ([#2358](https://github.com/stranske/Workflows/issues/2358)) ([88d7850](https://github.com/stranske/Workflows/commit/88d785032302e8cc663cd096f5bea47a85f403b7)), closes [#2344](https://github.com/stranske/Workflows/issues/2344)
* fall back to assembled claude prompt path ([#2067](https://github.com/stranske/Workflows/issues/2067)) ([84e7196](https://github.com/stranske/Workflows/commit/84e71963921e3e703f7e07fb90e991f7a3a6b205))
* finaliseSkip writes skip-count marker comment (issue [#2325](https://github.com/stranske/Workflows/issues/2325)) ([#2332](https://github.com/stranske/Workflows/issues/2332)) ([b5a326b](https://github.com/stranske/Workflows/commit/b5a326b0516f3c3b6b3773406208f2c5698143d9))
* group runtime dependency bumps ([7c07a3a](https://github.com/stranske/Workflows/commit/7c07a3ada881a542e10d94247013975f4889a854))
* group workflow llm dependency pins ([#2083](https://github.com/stranske/Workflows/issues/2083)) ([c6f2c49](https://github.com/stranske/Workflows/commit/c6f2c49d13a000bc69b9f7015ce80566cddc083b))
* **guard:** allow Wave 0 deprecated-workflow removals through Health 45 guard ([#2007](https://github.com/stranske/Workflows/issues/2007)) ([9a87e88](https://github.com/stranske/Workflows/commit/9a87e88315550c8f246817bb77e665f6d6c9d267))
* harden issue PR context marker decoding ([fd74ac9](https://github.com/stranske/Workflows/commit/fd74ac90fc51c23d4df0b7666622c6ac2688dbcb))
* harden pytest config discovery ([#2227](https://github.com/stranske/Workflows/issues/2227)) ([2a89714](https://github.com/stranske/Workflows/commit/2a89714b84903864def14a373de040147089c63d))
* harden pytest config pythonpath detection ([#2231](https://github.com/stranske/Workflows/issues/2231)) ([60ddb56](https://github.com/stranske/Workflows/commit/60ddb5615a7f1eabce1c5a52e3d0ee6df96ce1c3))
* harden sync review context storage ([3ec58b7](https://github.com/stranske/Workflows/commit/3ec58b79c2d54b0c3c13b9ba64ddc05fb541af17))
* harden sync review source fixes ([3156439](https://github.com/stranske/Workflows/commit/3156439a64571bde3e8a9ba655fb2b00b92a0849))
* harden synced dependency tooling ([08efd8a](https://github.com/stranske/Workflows/commit/08efd8ad97f9040a2db12c9167fda66648e30693))
* harden synced metrics parser ([5646eec](https://github.com/stranske/Workflows/commit/5646eec72d8a26c1bb053d602c977153c74cfadc))
* harden synced metrics parser ([4590511](https://github.com/stranske/Workflows/commit/459051114fd11b1a930ea04d0344e69dbad7f359))
* harden synced post-ci helpers ([#2433](https://github.com/stranske/Workflows/issues/2433)) ([adcfb62](https://github.com/stranske/Workflows/commit/adcfb6297a1243e1282eefc107e86fe2c3fe8a32))
* harden synced runner helpers ([#2044](https://github.com/stranske/Workflows/issues/2044)) ([2e359bb](https://github.com/stranske/Workflows/commit/2e359bbf806cd2871d608dc10475e3b2d2d81dcb))
* harden tracker matching and eligibility checkout ([#2121](https://github.com/stranske/Workflows/issues/2121)) ([40d5594](https://github.com/stranske/Workflows/commit/40d5594478a15aaa02c86d80d17ab5a243b0a7c6))
* **health-74:** re-baseline 7 stale template-drift allowlist entries ([#2397](https://github.com/stranske/Workflows/issues/2397)) ([f6378d5](https://github.com/stranske/Workflows/commit/f6378d53a36192ee1a17c9588be7c67a5b5df18c))
* ignore test helper modules in dependency sync ([#2221](https://github.com/stranske/Workflows/issues/2221)) ([221a83f](https://github.com/stranske/Workflows/commit/221a83f7799169d25da52aff4e26b1c82b103bd4))
* include manifest path in contract load errors ([#2218](https://github.com/stranske/Workflows/issues/2218)) ([0833781](https://github.com/stranske/Workflows/commit/083378150435ce77df939ce9d3a5274029084ccf))
* infer agent from branch before falling back to default ([91fda11](https://github.com/stranske/Workflows/commit/91fda1154140ed40fc5d195fe4c1e406e5263e72))
* **integration:** sync pytest template pin ([#2432](https://github.com/stranske/Workflows/issues/2432)) ([c9890a4](https://github.com/stranske/Workflows/commit/c9890a41ccd38bb89c0bdd3bf776c77d6f707d20))
* **issue-pr-context:** floor token estimate at chars/4 to honor budget on compressible inputs ([#2035](https://github.com/stranske/Workflows/issues/2035)) ([14712a7](https://github.com/stranske/Workflows/commit/14712a74486e8cc0325e7a818896dd75b32865ec))
* keep autofix pins out of template sync ([4a242d0](https://github.com/stranske/Workflows/commit/4a242d0dee51ed00e3a271e3441af475ffbb0597))
* keep dev tool sync pins exact ([#2438](https://github.com/stranske/Workflows/issues/2438)) ([2e6a216](https://github.com/stranske/Workflows/commit/2e6a216df056fddbea5fbb91171288137485fb4c))
* keep OpenAI embedding api key runtime-compatible ([d6671de](https://github.com/stranske/Workflows/commit/d6671de8acc0e2116ff750242503d71abeed5e5f))
* keep OpenAI embedding api key runtime-compatible ([ed2b6d1](https://github.com/stranske/Workflows/commit/ed2b6d12b00eb2ba419ca562744195e03132f44b))
* keep OpenAI embedding key typed ([dac84c9](https://github.com/stranske/Workflows/commit/dac84c9ea5fb5a3269de9ce10caa134d16f57886))
* keep packaged test helper detection ([f375fd1](https://github.com/stranske/Workflows/commit/f375fd1c92f6cb0569f4c793dd1885eb49e698f2))
* keep synced metrics script self-contained ([6456318](https://github.com/stranske/Workflows/commit/6456318693452d93e6e4be49edb4f82ba62e883a))
* keep synced metrics script self-contained ([ca668dd](https://github.com/stranske/Workflows/commit/ca668dd1d60b54742ef3a94edfa96b7ef857e648))
* keepalive no-checklist handling + state-fingerprint 401/403 fallback ([#2010](https://github.com/stranske/Workflows/issues/2010)) ([3e95db2](https://github.com/stranske/Workflows/commit/3e95db222c008dacb5eedb7f74d5c6c288bf494b))
* **keepalive:** bound completed run-cap lookback ([#2322](https://github.com/stranske/Workflows/issues/2322)) ([0af9af7](https://github.com/stranske/Workflows/commit/0af9af7babd27ce1c5e3664149f610b83f9e12f6))
* **keepalive:** honor dry-run for post-work mutations ([#2269](https://github.com/stranske/Workflows/issues/2269)) ([#2293](https://github.com/stranske/Workflows/issues/2293)) ([d82b31b](https://github.com/stranske/Workflows/commit/d82b31b2a72d33635fda5c9f456f2decd8c78dff))
* **keepalive:** normaliseConfig preserves verifier_agent / progress_review_threshold / complete_gate_failure_rounds ([#2329](https://github.com/stranske/Workflows/issues/2329)) ([72e7551](https://github.com/stranske/Workflows/commit/72e75514601b68e2e8c7105c987d31da8bc5db4c))
* **langsmith:** stop zero-signal dashboard churn ([#2273](https://github.com/stranske/Workflows/issues/2273)) ([f5fcb08](https://github.com/stranske/Workflows/commit/f5fcb088dbca9cadd5ac0292e8b1dcfc0fc10ee0))
* **maint-65:** add idempotent label docs sync tests ([#1992](https://github.com/stranske/Workflows/issues/1992)) ([d5fd721](https://github.com/stranske/Workflows/commit/d5fd721f4039f5c4222cf03167d6db358560a3cc))
* **maint-69:** open ops issue on sync failure ([#1977](https://github.com/stranske/Workflows/issues/1977)) ([256b29c](https://github.com/stranske/Workflows/commit/256b29ca07a2b8fd6f566f55097eabb674457f5b))
* **maint:** use published action versions in bootstrap workflow ([edf3125](https://github.com/stranske/Workflows/commit/edf3125455a1241f22f19042d43f2944144920f1))
* narrow workflow sync acceptance markers ([68841e0](https://github.com/stranske/Workflows/commit/68841e01bead5fe8d60e9fb4270b8865cb9def5f))
* narrow workflow sync acceptance markers ([01a009b](https://github.com/stranske/Workflows/commit/01a009b5d156fa17216d00d616909020fe69299e))
* pass OpenAI embeddings api key as SecretStr ([7761664](https://github.com/stranske/Workflows/commit/77616646727b5ff8a96e3ce74a8f19ecaff71502))
* pass OpenAI embeddings api key as SecretStr ([aa6f19a](https://github.com/stranske/Workflows/commit/aa6f19a0022e396aa2131cc4a78d77dcbfe320f6))
* pass OpenAI embeddings api key as string ([#2255](https://github.com/stranske/Workflows/issues/2255)) ([ee3ef5a](https://github.com/stranske/Workflows/commit/ee3ef5a07526baae974431e9fd40ad4a32895ed9))
* pass OpenAI embeddings api key correctly ([#2253](https://github.com/stranske/Workflows/issues/2253)) ([220e4d5](https://github.com/stranske/Workflows/commit/220e4d503270402f9ab647f40359b9ea770308d9))
* pass PR number to fingerprint persistence ([8daf535](https://github.com/stranske/Workflows/commit/8daf535b83dba502dfd0a290417f4856456bb536))
* pin reusable ci workflows checkout ref ([#2068](https://github.com/stranske/Workflows/issues/2068)) ([1495e2d](https://github.com/stranske/Workflows/commit/1495e2d71e292708d5b41da7cb6cec4f8f806ebd))
* prefer gpt-5.5 for chatgpt codex runs ([#2239](https://github.com/stranske/Workflows/issues/2239)) ([b88c06d](https://github.com/stranske/Workflows/commit/b88c06d19ecf49c441a01560aae61fe10a679b50))
* preserve label-only tracker matching ([#2120](https://github.com/stranske/Workflows/issues/2120)) ([f5e74e0](https://github.com/stranske/Workflows/commit/f5e74e0f1cdf95e8d237d12cdc63bbf53f1f6439))
* preserve metrics after partial parse errors ([44d51b7](https://github.com/stranske/Workflows/commit/44d51b72f58af2242821fae89108ea2c8d4d2d2c))
* preserve metrics after partial parse errors ([088fd4f](https://github.com/stranske/Workflows/commit/088fd4f8bd40479ac83452833a7442a4e4f30eb8))
* read pytest pythonpath configs ([#2226](https://github.com/stranske/Workflows/issues/2226)) ([1889240](https://github.com/stranske/Workflows/commit/18892408ec48b75a020f49435add3abec4be57c0))
* refine packaged test module detection ([#2225](https://github.com/stranske/Workflows/issues/2225)) ([d0a03fc](https://github.com/stranske/Workflows/commit/d0a03fccf2d7417ee2f6dd1179b0ad9cf42a39c1))
* refine test helper dependency detection ([#2222](https://github.com/stranske/Workflows/issues/2222)) ([edca117](https://github.com/stranske/Workflows/commit/edca1176fcce7cbb661e8b639c6f891863d460af))
* require coverage artifacts for coverage guard run ([#2164](https://github.com/stranske/Workflows/issues/2164)) ([c3f0074](https://github.com/stranske/Workflows/commit/c3f00747347439f9bc6f023734df6f8b7aa682c9))
* require tracker identity markers ([#2050](https://github.com/stranske/Workflows/issues/2050)) ([b68d433](https://github.com/stranske/Workflows/commit/b68d433a1f21a6bf420d98ccfad0c650606febb8))
* resolve pythonpath review debt ([#2232](https://github.com/stranske/Workflows/issues/2232)) ([b5491d8](https://github.com/stranske/Workflows/commit/b5491d83a1ef746a37e085ac8a6a80dc2ad62949))
* resolve remaining sync review debt ([6d24b9a](https://github.com/stranske/Workflows/commit/6d24b9a0fd855df3bcec9c55b9fbcd5e26fce02f))
* resolve reusable CI helper checkouts to the pinned ref ([#2346](https://github.com/stranske/Workflows/issues/2346)) ([901210f](https://github.com/stranske/Workflows/commit/901210fe0b09dec38d43c0756cc34c0dd1235330))
* resolve sync helper review debt ([610531f](https://github.com/stranske/Workflows/commit/610531f9d9f2892d22ae5b67df31d05ab3435e98))
* resolve sync helper review debt ([b683275](https://github.com/stranske/Workflows/commit/b683275a9a32a1b8253fc620f9ed3c7584532322))
* resolve sync review followup markers ([c2065bd](https://github.com/stranske/Workflows/commit/c2065bdf597d9e9c08e3cb59a15cd88db4686443))
* resolve sync tracker review debt ([e863c86](https://github.com/stranske/Workflows/commit/e863c860e6d4fffdf2863adf489ae914ad6e3306))
* resolve sync tracker review debt ([bb4d1b9](https://github.com/stranske/Workflows/commit/bb4d1b95248c758f62874494bc115639ed1c7ea8))
* resolve synced API client review debt ([#2250](https://github.com/stranske/Workflows/issues/2250)) ([47cc9bb](https://github.com/stranske/Workflows/commit/47cc9bbc8365faa6f0c7869fd64c1e69a6eda20d))
* resolve synced review debt ([#2248](https://github.com/stranske/Workflows/issues/2248)) ([28ef54c](https://github.com/stranske/Workflows/commit/28ef54ccfac96ef4899536d18eb5b76f6563b29f))
* resolve synced script type hygiene ([551f804](https://github.com/stranske/Workflows/commit/551f804fa083ed5003866b4a391ded2379d05835))
* resolve synced typecheck and gate summary failures ([c989974](https://github.com/stranske/Workflows/commit/c989974d7f676d3acbb6ccaf0e667afa6aca0184))
* resolve WORKFLOWS_STEWARD from env or module location in round2_runner ([#2331](https://github.com/stranske/Workflows/issues/2331)) ([6f80da4](https://github.com/stranske/Workflows/commit/6f80da4f87b9ff818b8fbaa86cce36dbba243058))
* retain langsmith fleet rollup artifact ([#2424](https://github.com/stranske/Workflows/issues/2424)) ([4744865](https://github.com/stranske/Workflows/commit/4744865dd6e59bcbaf6e43dd8e4ae8e9b1c136ce))
* route lock-held instructions to skip in keepalive worker gate ([#2330](https://github.com/stranske/Workflows/issues/2330)) ([af245c2](https://github.com/stranske/Workflows/commit/af245c261bf995439400564d4fccb0c4e97c9f3f))
* sanitize auto-pilot LangSmith env exports ([#2125](https://github.com/stranske/Workflows/issues/2125)) ([93a6c29](https://github.com/stranske/Workflows/commit/93a6c29c9fec486356cf5dd0a01db40177708efd))
* satisfy reusable ci scope mypy ([66e29b2](https://github.com/stranske/Workflows/commit/66e29b2a304168c228987840175c7df26ad0c45f))
* satisfy reusable ci scope mypy ([06166d9](https://github.com/stranske/Workflows/commit/06166d9c0dd483d037c66304a4c5c7abbfb97776))
* satisfy sync criterion ruff lint ([72e3bb4](https://github.com/stranske/Workflows/commit/72e3bb479439dbdbe8cd015608f74b24e07aad9e))
* satisfy sync criterion ruff lint ([ec518ad](https://github.com/stranske/Workflows/commit/ec518adbf5e29242eb50617bbd7c96fb83a1b30c))
* **security:** harden dependency bot actor checks ([#2429](https://github.com/stranske/Workflows/issues/2429)) ([5025c34](https://github.com/stranske/Workflows/commit/5025c34e7da551f266a462c6b644822d98c046e4))
* **selftest:** treat skipped zero-scenario runs as a clean pass ([#2307](https://github.com/stranske/Workflows/issues/2307)) ([a2c839a](https://github.com/stranske/Workflows/commit/a2c839aa3e3541272cb988485fe6a7c3c70d853b))
* simplify embedding provider model support ([#2252](https://github.com/stranske/Workflows/issues/2252)) ([476290c](https://github.com/stranske/Workflows/commit/476290c36aed3e2138298ba6fcb571368eeeac08))
* size round-2 subprocess timeout to full multi-turn budget ([#2334](https://github.com/stranske/Workflows/issues/2334)) ([8eb8a86](https://github.com/stranske/Workflows/commit/8eb8a86f78937299d69cc95504a1973c6f57d58f)), closes [#2326](https://github.com/stranske/Workflows/issues/2326)
* skip trip-planner vendored node modules sync ([#1969](https://github.com/stranske/Workflows/issues/1969)) ([809ee94](https://github.com/stranske/Workflows/commit/809ee94a1e15f0f65008fd6b2c838c22cb75559a))
* spawn agent in new session and use killpg to terminate process group ([#2333](https://github.com/stranske/Workflows/issues/2333)) ([6e7d3ab](https://github.com/stranske/Workflows/commit/6e7d3ab4465a0bdad12a9e46e10d4f43321fa108))
* sync gate summary helper to consumers ([#2427](https://github.com/stranske/Workflows/issues/2427)) ([dc55958](https://github.com/stranske/Workflows/commit/dc55958f8d7dd9eae35af202193df0d24be23eb0))
* sync integration dev tool pins ([#2436](https://github.com/stranske/Workflows/issues/2436)) ([f1babd5](https://github.com/stranske/Workflows/commit/f1babd519099c6705513b7b057b4fb72be45c013))
* sync reference pack helper to consumers ([d157bc1](https://github.com/stranske/Workflows/commit/d157bc1d800b30bf9b0da3d2927da1176342ed70))
* sync reference pack helper to consumers ([d2051ad](https://github.com/stranske/Workflows/commit/d2051ad8b2f401a0d313668e25d9ab3435611d26))
* **sync:** keep Template create-only workflows current ([a4968aa](https://github.com/stranske/Workflows/commit/a4968aaf2fff456b333f4874cd94e3f8b796ffa1))
* **sync:** manage docs/SETUP_CHECKLIST.md via the consumer sync manifest ([#2168](https://github.com/stranske/Workflows/issues/2168)) ([6c539be](https://github.com/stranske/Workflows/commit/6c539bea3232ae494d4d23f623a46ee5331965ad))
* **sync:** retire legacy consumer orchestrator ([#2163](https://github.com/stranske/Workflows/issues/2163)) ([08607f6](https://github.com/stranske/Workflows/commit/08607f6553ee4b376326c59385f0164b9c6f20f1))
* **templates:** add error_classifier.js to sparse-checkout in 5 consumer workflows ([#2398](https://github.com/stranske/Workflows/issues/2398)) ([07e521b](https://github.com/stranske/Workflows/commit/07e521b5044e75c746fbee37c8fc354ff083ecaf))
* **template:** unblock consumer-repo bootstrap (default_workflow_permissions, ci.yml pull_request trigger, guard allowlist) ([#2157](https://github.com/stranske/Workflows/issues/2157)) ([fe0dbbb](https://github.com/stranske/Workflows/commit/fe0dbbbbb2378c1f1cf22640d24ede4531ee84f7))
* type ci triage llm client ([#2437](https://github.com/stranske/Workflows/issues/2437)) ([7267107](https://github.com/stranske/Workflows/commit/726710701c872f70fb6d5325816e7ec862089097))
* unblock app baseline kit typecheck ([#2215](https://github.com/stranske/Workflows/issues/2215)) ([b902b42](https://github.com/stranske/Workflows/commit/b902b42fb1c8f19fcd1312115f23807508bc90f5))
* unblock dev version sync freshness reporting ([#1974](https://github.com/stranske/Workflows/issues/1974)) ([f9dbb10](https://github.com/stranske/Workflows/commit/f9dbb105cb3a639f83224500489fb7eb93155a2c))
* unblock renovate workflow updates ([#2426](https://github.com/stranske/Workflows/issues/2426)) ([dc781a8](https://github.com/stranske/Workflows/commit/dc781a85f1c12baa089f264e7fb25ea06b690857))
* unblock sync template gate failures ([#2217](https://github.com/stranske/Workflows/issues/2217)) ([6c97b27](https://github.com/stranske/Workflows/commit/6c97b27fb653923bd430cdd0f35ffdc27d00d95f))
* use canonical setup checklist maintenance link ([#2216](https://github.com/stranske/Workflows/issues/2216)) ([e2f4fde](https://github.com/stranske/Workflows/commit/e2f4fde21ac787772c8e9f4f8e551498bc543ade))
* use local eligibility action in workflows ([#2116](https://github.com/stranske/Workflows/issues/2116)) ([c5924e6](https://github.com/stranske/Workflows/commit/c5924e6ede6ca3e151e5d24dd09bd3986d9d0483))
* **verifier:** floor verdict at CONCERNS when CI failed on merge commit ([#2271](https://github.com/stranske/Workflows/issues/2271)) ([ec5fd58](https://github.com/stranske/Workflows/commit/ec5fd5862013c03c29f16e36d91bee45807f690a))
* **verifier:** include retry classifier in sparse checkouts ([c5ae1f5](https://github.com/stranske/Workflows/commit/c5ae1f5f7370504f74ee475b197117cb1824c739))
* **verifier:** pass checked PR number to reusable run ([e44246e](https://github.com/stranske/Workflows/commit/e44246ec1cdcfdccaf8c5e28ef7f42b87dce0ad4))
* **workflows:** error_classifier.js in root sparse-checkouts (+ green up the two pre-existing CI failures) ([#2402](https://github.com/stranske/Workflows/issues/2402)) ([494a262](https://github.com/stranske/Workflows/commit/494a2620485b7c18b3b77be62e329bb8504825d6))

## [1.5.0](https://github.com/stranske/Workflows/compare/v1.4.0...v1.5.0) (2026-06-17)


### Features

* **#2336:** add agent-stub garbage collector (prune_agent_stubs.py + maint-84) ([#2339](https://github.com/stranske/Workflows/issues/2339)) ([e43b361](https://github.com/stranske/Workflows/commit/e43b36147923303e27daca30d13ff2f8a0dbf8a4))
* add agent-event-eligibility composite action ([8c7c215](https://github.com/stranske/Workflows/commit/8c7c215cc2a88605684e357d7a53443dc07dcb3a))
* add artifact-cache composite action ([154d5a2](https://github.com/stranske/Workflows/commit/154d5a2e45a4d5428f4545d448a0d7a23a25e1fe))
* add deterministic docs-drift detector (scripts/check_docs_drift.py) ([#2416](https://github.com/stranske/Workflows/issues/2416)) ([c38cdd6](https://github.com/stranske/Workflows/commit/c38cdd6a0b27c60c9adf3d6ea3d2640084048d59))
* add issue-pr-context-assembly helper with token budget caps ([b0a0bc9](https://github.com/stranske/Workflows/commit/b0a0bc9eb5665d3013640157ccdd435eaf73e7bb))
* add path-classifier action ([#2000](https://github.com/stranske/Workflows/issues/2000)) ([c914b9a](https://github.com/stranske/Workflows/commit/c914b9ae05583862a9dcfad5982b4a754889852d))
* add release-please for automated releases ([#2408](https://github.com/stranske/Workflows/issues/2408)) ([4e380d1](https://github.com/stranske/Workflows/commit/4e380d18ed1825156ed6a308a5de3547f3ea47f2))
* add reusable-ci-scope helper for changed-input scenario selection ([6f8c388](https://github.com/stranske/Workflows/commit/6f8c388ef96a8275e101ac71d220dedcb10fe740))
* add Semgrep CE security scan (health-52-semgrep.yml) ([#2375](https://github.com/stranske/Workflows/issues/2375)) ([165f019](https://github.com/stranske/Workflows/commit/165f019bcc2bb4855dac00a7b39681ea3517f6c3))
* add shared runner library for prompt assembly + dispatch debounce ([#2024](https://github.com/stranske/Workflows/issues/2024)) ([cd18b3e](https://github.com/stranske/Workflows/commit/cd18b3e761d6483ec96a1d05a17b4712e5bb0ae3))
* add shared verifier config module ([#2038](https://github.com/stranske/Workflows/issues/2038)) ([7952540](https://github.com/stranske/Workflows/commit/7952540763fe342531e91b73eec1aea25eb28cde))
* add state-fingerprint shared helper for unchanged-state skip ([#1998](https://github.com/stranske/Workflows/issues/1998)) ([ac4b539](https://github.com/stranske/Workflows/commit/ac4b539c324c54ee8b53b0b57be389ee700413da))
* add sync-tracker-state shared library ([7e0c7ee](https://github.com/stranske/Workflows/commit/7e0c7eea16fe30b52124d75c86402616f747e242))
* add sync-tracker-state shared library ([89af857](https://github.com/stranske/Workflows/commit/89af8579f88c3ff7522780eb0ac85caf15d6f8d8))
* **agents:** add Cursor as a keepalive coding agent ([#2317](https://github.com/stranske/Workflows/issues/2317)) ([c505126](https://github.com/stranske/Workflows/commit/c50512601f8511951f2f8cb6549f8f33c94ec3b1))
* **agents:** wire agent:cursor into the autofix loop (Phase 1b) ([#2321](https://github.com/stranske/Workflows/issues/2321)) ([dbd9985](https://github.com/stranske/Workflows/commit/dbd998579752c0e06f4a429c418969c25430543e))
* **baseline-kit:** JSON/API response snapshot helper (api-snapshot modality) ([#2207](https://github.com/stranske/Workflows/issues/2207)) ([ea8ab51](https://github.com/stranske/Workflows/commit/ea8ab51fe05adb11087c29d0c669814ee50c39c9))
* **ci:** add maint-48 monthly docs-drift audit (seeds a scoped lane-actionable issue) ([#2367](https://github.com/stranske/Workflows/issues/2367)) ([d802198](https://github.com/stranske/Workflows/commit/d802198778bbfecf87904dbf1b4f079cf535959c))
* **ci:** add OpenSSF Scorecard report-only workflow ([#2376](https://github.com/stranske/Workflows/issues/2376)) ([#2377](https://github.com/stranske/Workflows/issues/2377)) ([d901069](https://github.com/stranske/Workflows/commit/d901069f322190b50a2b13540f539baadb267dc2))
* **ci:** add reusable cross-repo smoke workflow ([#2378](https://github.com/stranske/Workflows/issues/2378)) ([036af6c](https://github.com/stranske/Workflows/commit/036af6c05ac4d2f70e87bbd55c3cbaf2e8720220))
* extract auto-pilot transition logic ([#2051](https://github.com/stranske/Workflows/issues/2051)) ([a7bea98](https://github.com/stranske/Workflows/commit/a7bea98803b51d5354f6aac1111c71c5c0373ec7))
* **keepalive:** enforce pause/needs-human guardrails in the loop + level-based sweep ([#2267](https://github.com/stranske/Workflows/issues/2267)) ([#2283](https://github.com/stranske/Workflows/issues/2283)) ([b27df78](https://github.com/stranske/Workflows/commit/b27df78d2b5f28b833f1feefacd91a49d6d5ffeb))
* **maint:** automate fresh-consumer bootstrap GitHub-settings toggles ([#2170](https://github.com/stranske/Workflows/issues/2170)) ([#2171](https://github.com/stranske/Workflows/issues/2171)) ([31cd968](https://github.com/stranske/Workflows/commit/31cd968f3afaf9dc5d72de35afc59ce5b5fff36f))
* register stranske/learning-management-system as first-party consumer ([#2156](https://github.com/stranske/Workflows/issues/2156)) ([a0354c3](https://github.com/stranske/Workflows/commit/a0354c32b35a7c8650a0c5a68cd6775560a794d5))
* **repo-review:** cycle-bind blanket approvals (stale-feedback guard) ([#2272](https://github.com/stranske/Workflows/issues/2272) core) ([#2285](https://github.com/stranske/Workflows/issues/2285)) ([d2488e5](https://github.com/stranske/Workflows/commit/d2488e56fd4cb6838155c05453c6892d300f528b))
* **test:** add bot comment handler fixture coverage ([#2047](https://github.com/stranske/Workflows/issues/2047)) ([9bea92b](https://github.com/stranske/Workflows/commit/9bea92b2a0820719f459e751a448736a1e264704))
* **test:** add contract fixtures for reusable-10-ci-python inputs and artifacts ([#2055](https://github.com/stranske/Workflows/issues/2055)) ([63dc635](https://github.com/stranske/Workflows/commit/63dc635bdd6f9efdcfa44b7f790838004157119b))
* **test:** add fixture coverage for maint-50 tool-version parsing ([#2054](https://github.com/stranske/Workflows/issues/2054)) ([7364038](https://github.com/stranske/Workflows/commit/7364038c84ca597d9d0c8d068e926ba77bc651fd))
* **test:** add issue intake import fixtures ([#2053](https://github.com/stranske/Workflows/issues/2053)) ([6f96675](https://github.com/stranske/Workflows/commit/6f966752317b523305d36dbc3422353852cbef78))
* validate agent registry capacity blocks ([#2353](https://github.com/stranske/Workflows/issues/2353)) ([7d01d66](https://github.com/stranske/Workflows/commit/7d01d669128891cc3257da98e0098752b8a3dd80))
* wire agent-event-eligibility into 8 event-no-op-gate workflows ([#2003](https://github.com/stranske/Workflows/issues/2003)) ([6132c28](https://github.com/stranske/Workflows/commit/6132c28b6a9daef62e4a36f5abda716b1be67b48))
* wire artifact-cache into workflows ([#2042](https://github.com/stranske/Workflows/issues/2042)) ([ba538b0](https://github.com/stranske/Workflows/commit/ba538b0ef3c6f5a323c2fc8ff1ce633b1de25a71))
* wire issue-pr-context-assembly into 5 workflows ([#2026](https://github.com/stranske/Workflows/issues/2026)) ([fdb4c0f](https://github.com/stranske/Workflows/commit/fdb4c0f7ba1b54b7965212c3d27796a8bd640e99))
* wire path-classifier into 4 first-party CI gate workflows (Workflows-side) ([#2001](https://github.com/stranske/Workflows/issues/2001)) ([0e0674d](https://github.com/stranske/Workflows/commit/0e0674d28914e6aab3b434619a8a1d9eecdce149))
* wire reusable-ci-scope into 4 reusable-CI workflows ([#2043](https://github.com/stranske/Workflows/issues/2043)) ([c5c29ac](https://github.com/stranske/Workflows/commit/c5c29acf03a96b7f81ed5919b5d646d33f52e929))
* wire runner library into workflows ([#2027](https://github.com/stranske/Workflows/issues/2027)) ([f12a97b](https://github.com/stranske/Workflows/commit/f12a97b1bbbe684b20eb07c892100b63ce4e38b0))
* wire shared verifier config ([#2041](https://github.com/stranske/Workflows/issues/2041)) ([6bfb733](https://github.com/stranske/Workflows/commit/6bfb733d277a8132c5f1b2b98a77740c2906400e))
* wire state-fingerprint into 6 unchanged-state-skip workflows ([#2002](https://github.com/stranske/Workflows/issues/2002)) ([98f18b8](https://github.com/stranske/Workflows/commit/98f18b8cb57e94ee34ed9a00344a1e3d8a02abd2))
* wire sync-tracker-state library into sync workflows ([#2025](https://github.com/stranske/Workflows/issues/2025)) ([129cfc0](https://github.com/stranske/Workflows/commit/129cfc00ee80ee14ca0860e7fe1a573435653ebc))


### Bug Fixes

* add artifact cache consumer template ([f870067](https://github.com/stranske/Workflows/commit/f87006724d2e6f588038d315f4d3ea23bf00c16d))
* add artifact cache consumer template ([ada487e](https://github.com/stranske/Workflows/commit/ada487ed1410dc7a0fcb395186504cf08971880b))
* address Collab Admin sync review blockers ([8ac4b6f](https://github.com/stranske/Workflows/commit/8ac4b6f73d03ff7d98bd126c20e52e574c38a946))
* address consumer sync review feedback ([9c68799](https://github.com/stranske/Workflows/commit/9c687996e48384e41529dbffb25ac37d0d14f63c))
* address current sync review blockers ([d9a92a4](https://github.com/stranske/Workflows/commit/d9a92a4ff0545eff99b7bf7aada93c6cfbbfaea6))
* address current sync review blockers ([38d53d3](https://github.com/stranske/Workflows/commit/38d53d35018cab2c6352ce5910ec0d2514b45f55))
* address final sync review debt ([#2069](https://github.com/stranske/Workflows/issues/2069)) ([b944e1c](https://github.com/stranske/Workflows/commit/b944e1c6ae70e10fbc612d543957e524b09785fc))
* address refreshed sync review blockers ([#1945](https://github.com/stranske/Workflows/issues/1945)) ([f896bcb](https://github.com/stranske/Workflows/commit/f896bcbf71356eb95128062f53c1a8ccd7bae9d5))
* address replacement sync review blockers ([#2060](https://github.com/stranske/Workflows/issues/2060)) ([e09cfbb](https://github.com/stranske/Workflows/commit/e09cfbb411eabab32448e148ba491675d40e0f22))
* address replacement sync review debt ([3990dcb](https://github.com/stranske/Workflows/commit/3990dcbc47af3ddf1528d69373776744e8cf880c))
* address replacement sync review debt ([12c598a](https://github.com/stranske/Workflows/commit/12c598ad5be15b7e08da0eb44182978e8d0cf87a))
* address sync helper review debt ([50ad3bc](https://github.com/stranske/Workflows/commit/50ad3bca0d53b081e743f2603444ed2888d692e6))
* address sync helper review debt ([45e0058](https://github.com/stranske/Workflows/commit/45e00580ea8e59626e59dea71b0a41bb84959512))
* address sync review automation debt ([#2062](https://github.com/stranske/Workflows/issues/2062)) ([1339094](https://github.com/stranske/Workflows/commit/1339094087e2552adb4be8fc19391a65f6a6dc25))
* address sync review blockers ([#2058](https://github.com/stranske/Workflows/issues/2058)) ([2f3ae1d](https://github.com/stranske/Workflows/commit/2f3ae1dfdacf716ca9d39be9cc05160190765bf0))
* address sync review blockers ([#2059](https://github.com/stranske/Workflows/issues/2059)) ([8b12c11](https://github.com/stranske/Workflows/commit/8b12c11376e4c87f0f3def88c8b34c302d5c4b5a))
* address sync review feedback ([a3b2043](https://github.com/stranske/Workflows/commit/a3b2043b02fb08f2c1dc60f62ff168ea2509cf5e))
* address sync review feedback ([c8253fb](https://github.com/stranske/Workflows/commit/c8253fbc3e10f8a3a74e1b79dce7dd05b54caf80))
* address sync review feedback ([b975c90](https://github.com/stranske/Workflows/commit/b975c900bcb4fa40d9ab04ad6cf78485f7933469))
* address sync review follow-ups ([#2119](https://github.com/stranske/Workflows/issues/2119)) ([f3098b7](https://github.com/stranske/Workflows/commit/f3098b759f619007b4850f52956ef7525273f651))
* address sync review followups ([#2063](https://github.com/stranske/Workflows/issues/2063)) ([be246c1](https://github.com/stranske/Workflows/commit/be246c17ba7041107c4a0fc5c4cf6e6ccaf46505))
* address sync review helper feedback ([#2040](https://github.com/stranske/Workflows/issues/2040)) ([5f2cdce](https://github.com/stranske/Workflows/commit/5f2cdcefbc90142e95a564351f84900315915214))
* address sync review rerun blockers ([598469d](https://github.com/stranske/Workflows/commit/598469d200e8498c131c169d7d319abeaa2c4036))
* address sync review rerun blockers ([186176a](https://github.com/stranske/Workflows/commit/186176ae9398873d41e1bc1781aade98b93ccfbc))
* address sync review source blockers ([#1940](https://github.com/stranske/Workflows/issues/1940)) ([3546ba5](https://github.com/stranske/Workflows/commit/3546ba58036e097e10202e05d49ac20ca6d860d5))
* address sync review source context regressions ([#1957](https://github.com/stranske/Workflows/issues/1957)) ([aae9aaf](https://github.com/stranske/Workflows/commit/aae9aaf0f5abb9041cdf29cd628d89bc53addd73))
* address sync source review blockers ([#1941](https://github.com/stranske/Workflows/issues/1941)) ([e8b35a3](https://github.com/stranske/Workflows/commit/e8b35a3c9216220c2f00dd01de6803798c9785f8))
* align autofix tool pin ownership ([#1971](https://github.com/stranske/Workflows/issues/1971)) ([f185e71](https://github.com/stranske/Workflows/commit/f185e71e4672169088c37a5a16132587045a21ba))
* align weekly metrics review contracts ([31af196](https://github.com/stranske/Workflows/commit/31af196c0530471372ed3ce6c5740caba0bf40fb))
* allow post ci summary path execution ([a03c6ff](https://github.com/stranske/Workflows/commit/a03c6ff48a237a1725df2f34ed0a44d978e70e41))
* allow post ci summary path execution ([5e0c177](https://github.com/stranske/Workflows/commit/5e0c177293ff5e0e67f28a8a96e34b512bd2952f))
* **app-baseline-kit:** ship PEP 561 py.typed marker ([#2204](https://github.com/stranske/Workflows/issues/2204)) ([13f9488](https://github.com/stranske/Workflows/commit/13f94883220bbfb0ca69a4666fb44a49e0ae8172))
* **autofix:** remove invalid workflow_job trigger from consumer template ([#2111](https://github.com/stranske/Workflows/issues/2111)) ([9c0b8fe](https://github.com/stranske/Workflows/commit/9c0b8fe56a3ae867ab8b704675ed1c6f4e683a56))
* avoid packaged test submodule masking ([29b5a38](https://github.com/stranske/Workflows/commit/29b5a38c8206e6de9b2f054744252ef885ad61c2))
* **backplane:** conformance gate skips on missing run envelope ([a16f3c4](https://github.com/stranske/Workflows/commit/a16f3c41e0ce8d22a42711c0dbf7a757599411db))
* bound coverage guard artifact discovery ([#2166](https://github.com/stranske/Workflows/issues/2166)) ([f264f8f](https://github.com/stranske/Workflows/commit/f264f8f4d2e56d46597f6eb9d404ff8153108476))
* bump claude code review action ([#2084](https://github.com/stranske/Workflows/issues/2084)) ([3365ea9](https://github.com/stranske/Workflows/commit/3365ea99cf254fdbe7ec244041a32209cbf42dd9))
* bump claude code review action ([#2147](https://github.com/stranske/Workflows/issues/2147)) ([8748c0b](https://github.com/stranske/Workflows/commit/8748c0b2c7e5854627469cc9073bae160c596fc7))
* bump Codex CLI for gpt-5.5 runs ([e84cd3d](https://github.com/stranske/Workflows/commit/e84cd3dbfc1af85333e6956c4b1f8186f0b7dafa))
* bump shared consumer workflow actions ([#2146](https://github.com/stranske/Workflows/issues/2146)) ([42b3291](https://github.com/stranske/Workflows/commit/42b3291c7a2f2d4b42c7e86116f319ca7d758170))
* bump shared llm dependency pins ([#2149](https://github.com/stranske/Workflows/issues/2149)) ([a450c06](https://github.com/stranske/Workflows/commit/a450c067ee36f630e3c12f45f932ea1cabea9cfc))
* bump synced Claude Code action pin ([#1970](https://github.com/stranske/Workflows/issues/1970)) ([05403e0](https://github.com/stranske/Workflows/commit/05403e0d20069547296171cad4951f8a9b815c1c))
* bump workflow llm anthropic pin ([#2061](https://github.com/stranske/Workflows/issues/2061)) ([7305a59](https://github.com/stranske/Workflows/commit/7305a59b70c54dc97b06bf328e5dd5a6a807e318))
* carry forward sync review followups ([#2117](https://github.com/stranske/Workflows/issues/2117)) ([aa5fca7](https://github.com/stranske/Workflows/commit/aa5fca74c8cf97d74d6847359c580925402f1080))
* cast ci triage llm clients ([#2439](https://github.com/stranske/Workflows/issues/2439)) ([0619452](https://github.com/stranske/Workflows/commit/061945267375b07e3af048440ee9bd1802a825d1))
* centralize checklist placeholder handling ([75c8462](https://github.com/stranske/Workflows/commit/75c8462e543d885f5a398a6d2e47d0767dd61018))
* clarify embedding provider import errors ([4f80749](https://github.com/stranske/Workflows/commit/4f80749627cee044886040427f6f0b1a6a1dbd8a))
* clear stale human blockers on keepalive success ([b01968e](https://github.com/stranske/Workflows/commit/b01968e878c83c83c949e894de5c64c0b4bfb48b))
* close remaining sync review debt ([#2065](https://github.com/stranske/Workflows/issues/2065)) ([bbb552d](https://github.com/stranske/Workflows/commit/bbb552da057ae61d4473d43c4e9305cbed1aabf2))
* collect priority weekly artifacts from producers ([#1946](https://github.com/stranske/Workflows/issues/1946)) ([559c763](https://github.com/stranske/Workflows/commit/559c76326138b8e3fc9720d212747bbe2556ea3f))
* complete metrics NDJSON parser consolidation ([7d1021d](https://github.com/stranske/Workflows/commit/7d1021db9485662bc1bec8db77a43a4229f7773a))
* consolidate 4 local _read_ndjson copies to canonical ndjson_parser ([#2340](https://github.com/stranske/Workflows/issues/2340)) ([c850cbf](https://github.com/stranske/Workflows/commit/c850cbf57ac1f2fa6808cc2ba54c0fa3823523d8))
* count LangSmith trace URL coverage ([#2124](https://github.com/stranske/Workflows/issues/2124)) ([a616da4](https://github.com/stranske/Workflows/commit/a616da4b1f32ae745f1fc2e12da7c7f4cabf5960))
* **cursor:** default cursor-agent to --model auto (stop gpt-5.5 Max API burn) ([#2381](https://github.com/stranske/Workflows/issues/2381)) ([4afc44f](https://github.com/stranske/Workflows/commit/4afc44f33f046597179d66097473897bc05d732f))
* **deps:** regenerate stale requirements.lock + reconcile pytest pin ([#2404](https://github.com/stranske/Workflows/issues/2404)) ([4e5f6fa](https://github.com/stranske/Workflows/commit/4e5f6fa38b5a6dc56656b5b1079d97229b549ad8))
* detect workflow sync feedback context ([#2032](https://github.com/stranske/Workflows/issues/2032)) ([8226332](https://github.com/stranske/Workflows/commit/8226332fd9e28145d7c2440ec3a464357a3901f4))
* dispose draft keepalive PRs ([42dcbe8](https://github.com/stranske/Workflows/commit/42dcbe8341656e395a224af981a22d19feb5f50f))
* dispose draft keepalive PRs ([7b0d88b](https://github.com/stranske/Workflows/commit/7b0d88bf8097cf85faf58f62ce3fc123a6f945b3))
* **docs:** register agents-keepalive-sweep.yml in workflow inventories + EXPECTED_NAMES ([#2286](https://github.com/stranske/Workflows/issues/2286)) ([c22c889](https://github.com/stranske/Workflows/commit/c22c889a637275fb101de7bceee332b0e2490100))
* drop placeholder checklist rows ([f6cea45](https://github.com/stranske/Workflows/commit/f6cea4550208687bf62561c35d186840f09b7e82))
* enforce Health 74 template drift guard ([#2358](https://github.com/stranske/Workflows/issues/2358)) ([88d7850](https://github.com/stranske/Workflows/commit/88d785032302e8cc663cd096f5bea47a85f403b7)), closes [#2344](https://github.com/stranske/Workflows/issues/2344)
* fall back to assembled claude prompt path ([#2067](https://github.com/stranske/Workflows/issues/2067)) ([84e7196](https://github.com/stranske/Workflows/commit/84e71963921e3e703f7e07fb90e991f7a3a6b205))
* finaliseSkip writes skip-count marker comment (issue [#2325](https://github.com/stranske/Workflows/issues/2325)) ([#2332](https://github.com/stranske/Workflows/issues/2332)) ([b5a326b](https://github.com/stranske/Workflows/commit/b5a326b0516f3c3b6b3773406208f2c5698143d9))
* group runtime dependency bumps ([7c07a3a](https://github.com/stranske/Workflows/commit/7c07a3ada881a542e10d94247013975f4889a854))
* group workflow llm dependency pins ([#2083](https://github.com/stranske/Workflows/issues/2083)) ([c6f2c49](https://github.com/stranske/Workflows/commit/c6f2c49d13a000bc69b9f7015ce80566cddc083b))
* **guard:** allow Wave 0 deprecated-workflow removals through Health 45 guard ([#2007](https://github.com/stranske/Workflows/issues/2007)) ([9a87e88](https://github.com/stranske/Workflows/commit/9a87e88315550c8f246817bb77e665f6d6c9d267))
* harden issue PR context marker decoding ([fd74ac9](https://github.com/stranske/Workflows/commit/fd74ac90fc51c23d4df0b7666622c6ac2688dbcb))
* harden pytest config discovery ([#2227](https://github.com/stranske/Workflows/issues/2227)) ([2a89714](https://github.com/stranske/Workflows/commit/2a89714b84903864def14a373de040147089c63d))
* harden pytest config pythonpath detection ([#2231](https://github.com/stranske/Workflows/issues/2231)) ([60ddb56](https://github.com/stranske/Workflows/commit/60ddb5615a7f1eabce1c5a52e3d0ee6df96ce1c3))
* harden sync review context storage ([3ec58b7](https://github.com/stranske/Workflows/commit/3ec58b79c2d54b0c3c13b9ba64ddc05fb541af17))
* harden sync review source fixes ([3156439](https://github.com/stranske/Workflows/commit/3156439a64571bde3e8a9ba655fb2b00b92a0849))
* harden synced dependency tooling ([08efd8a](https://github.com/stranske/Workflows/commit/08efd8ad97f9040a2db12c9167fda66648e30693))
* harden synced metrics parser ([5646eec](https://github.com/stranske/Workflows/commit/5646eec72d8a26c1bb053d602c977153c74cfadc))
* harden synced metrics parser ([4590511](https://github.com/stranske/Workflows/commit/459051114fd11b1a930ea04d0344e69dbad7f359))
* harden synced post-ci helpers ([#2433](https://github.com/stranske/Workflows/issues/2433)) ([adcfb62](https://github.com/stranske/Workflows/commit/adcfb6297a1243e1282eefc107e86fe2c3fe8a32))
* harden synced runner helpers ([#2044](https://github.com/stranske/Workflows/issues/2044)) ([2e359bb](https://github.com/stranske/Workflows/commit/2e359bbf806cd2871d608dc10475e3b2d2d81dcb))
* harden tracker matching and eligibility checkout ([#2121](https://github.com/stranske/Workflows/issues/2121)) ([40d5594](https://github.com/stranske/Workflows/commit/40d5594478a15aaa02c86d80d17ab5a243b0a7c6))
* **health-74:** re-baseline 7 stale template-drift allowlist entries ([#2397](https://github.com/stranske/Workflows/issues/2397)) ([f6378d5](https://github.com/stranske/Workflows/commit/f6378d53a36192ee1a17c9588be7c67a5b5df18c))
* ignore test helper modules in dependency sync ([#2221](https://github.com/stranske/Workflows/issues/2221)) ([221a83f](https://github.com/stranske/Workflows/commit/221a83f7799169d25da52aff4e26b1c82b103bd4))
* include manifest path in contract load errors ([#2218](https://github.com/stranske/Workflows/issues/2218)) ([0833781](https://github.com/stranske/Workflows/commit/083378150435ce77df939ce9d3a5274029084ccf))
* infer agent from branch before falling back to default ([91fda11](https://github.com/stranske/Workflows/commit/91fda1154140ed40fc5d195fe4c1e406e5263e72))
* **integration:** sync pytest template pin ([#2432](https://github.com/stranske/Workflows/issues/2432)) ([c9890a4](https://github.com/stranske/Workflows/commit/c9890a41ccd38bb89c0bdd3bf776c77d6f707d20))
* **issue-pr-context:** floor token estimate at chars/4 to honor budget on compressible inputs ([#2035](https://github.com/stranske/Workflows/issues/2035)) ([14712a7](https://github.com/stranske/Workflows/commit/14712a74486e8cc0325e7a818896dd75b32865ec))
* keep autofix pins out of template sync ([4a242d0](https://github.com/stranske/Workflows/commit/4a242d0dee51ed00e3a271e3441af475ffbb0597))
* keep dev tool sync pins exact ([#2438](https://github.com/stranske/Workflows/issues/2438)) ([2e6a216](https://github.com/stranske/Workflows/commit/2e6a216df056fddbea5fbb91171288137485fb4c))
* keep OpenAI embedding api key runtime-compatible ([d6671de](https://github.com/stranske/Workflows/commit/d6671de8acc0e2116ff750242503d71abeed5e5f))
* keep OpenAI embedding api key runtime-compatible ([ed2b6d1](https://github.com/stranske/Workflows/commit/ed2b6d12b00eb2ba419ca562744195e03132f44b))
* keep OpenAI embedding key typed ([dac84c9](https://github.com/stranske/Workflows/commit/dac84c9ea5fb5a3269de9ce10caa134d16f57886))
* keep packaged test helper detection ([f375fd1](https://github.com/stranske/Workflows/commit/f375fd1c92f6cb0569f4c793dd1885eb49e698f2))
* keep synced metrics script self-contained ([6456318](https://github.com/stranske/Workflows/commit/6456318693452d93e6e4be49edb4f82ba62e883a))
* keep synced metrics script self-contained ([ca668dd](https://github.com/stranske/Workflows/commit/ca668dd1d60b54742ef3a94edfa96b7ef857e648))
* keepalive no-checklist handling + state-fingerprint 401/403 fallback ([#2010](https://github.com/stranske/Workflows/issues/2010)) ([3e95db2](https://github.com/stranske/Workflows/commit/3e95db222c008dacb5eedb7f74d5c6c288bf494b))
* **keepalive:** bound completed run-cap lookback ([#2322](https://github.com/stranske/Workflows/issues/2322)) ([0af9af7](https://github.com/stranske/Workflows/commit/0af9af7babd27ce1c5e3664149f610b83f9e12f6))
* **keepalive:** honor dry-run for post-work mutations ([#2269](https://github.com/stranske/Workflows/issues/2269)) ([#2293](https://github.com/stranske/Workflows/issues/2293)) ([d82b31b](https://github.com/stranske/Workflows/commit/d82b31b2a72d33635fda5c9f456f2decd8c78dff))
* **keepalive:** normaliseConfig preserves verifier_agent / progress_review_threshold / complete_gate_failure_rounds ([#2329](https://github.com/stranske/Workflows/issues/2329)) ([72e7551](https://github.com/stranske/Workflows/commit/72e75514601b68e2e8c7105c987d31da8bc5db4c))
* **langsmith:** stop zero-signal dashboard churn ([#2273](https://github.com/stranske/Workflows/issues/2273)) ([f5fcb08](https://github.com/stranske/Workflows/commit/f5fcb088dbca9cadd5ac0292e8b1dcfc0fc10ee0))
* **maint-65:** add idempotent label docs sync tests ([#1992](https://github.com/stranske/Workflows/issues/1992)) ([d5fd721](https://github.com/stranske/Workflows/commit/d5fd721f4039f5c4222cf03167d6db358560a3cc))
* **maint-69:** open ops issue on sync failure ([#1977](https://github.com/stranske/Workflows/issues/1977)) ([256b29c](https://github.com/stranske/Workflows/commit/256b29ca07a2b8fd6f566f55097eabb674457f5b))
* **maint:** use published action versions in bootstrap workflow ([edf3125](https://github.com/stranske/Workflows/commit/edf3125455a1241f22f19042d43f2944144920f1))
* narrow workflow sync acceptance markers ([68841e0](https://github.com/stranske/Workflows/commit/68841e01bead5fe8d60e9fb4270b8865cb9def5f))
* narrow workflow sync acceptance markers ([01a009b](https://github.com/stranske/Workflows/commit/01a009b5d156fa17216d00d616909020fe69299e))
* pass OpenAI embeddings api key as SecretStr ([7761664](https://github.com/stranske/Workflows/commit/77616646727b5ff8a96e3ce74a8f19ecaff71502))
* pass OpenAI embeddings api key as SecretStr ([aa6f19a](https://github.com/stranske/Workflows/commit/aa6f19a0022e396aa2131cc4a78d77dcbfe320f6))
* pass OpenAI embeddings api key as string ([#2255](https://github.com/stranske/Workflows/issues/2255)) ([ee3ef5a](https://github.com/stranske/Workflows/commit/ee3ef5a07526baae974431e9fd40ad4a32895ed9))
* pass OpenAI embeddings api key correctly ([#2253](https://github.com/stranske/Workflows/issues/2253)) ([220e4d5](https://github.com/stranske/Workflows/commit/220e4d503270402f9ab647f40359b9ea770308d9))
* pass PR number to fingerprint persistence ([8daf535](https://github.com/stranske/Workflows/commit/8daf535b83dba502dfd0a290417f4856456bb536))
* pin reusable ci workflows checkout ref ([#2068](https://github.com/stranske/Workflows/issues/2068)) ([1495e2d](https://github.com/stranske/Workflows/commit/1495e2d71e292708d5b41da7cb6cec4f8f806ebd))
* prefer gpt-5.5 for chatgpt codex runs ([#2239](https://github.com/stranske/Workflows/issues/2239)) ([b88c06d](https://github.com/stranske/Workflows/commit/b88c06d19ecf49c441a01560aae61fe10a679b50))
* preserve label-only tracker matching ([#2120](https://github.com/stranske/Workflows/issues/2120)) ([f5e74e0](https://github.com/stranske/Workflows/commit/f5e74e0f1cdf95e8d237d12cdc63bbf53f1f6439))
* preserve metrics after partial parse errors ([44d51b7](https://github.com/stranske/Workflows/commit/44d51b72f58af2242821fae89108ea2c8d4d2d2c))
* preserve metrics after partial parse errors ([088fd4f](https://github.com/stranske/Workflows/commit/088fd4f8bd40479ac83452833a7442a4e4f30eb8))
* read pytest pythonpath configs ([#2226](https://github.com/stranske/Workflows/issues/2226)) ([1889240](https://github.com/stranske/Workflows/commit/18892408ec48b75a020f49435add3abec4be57c0))
* refine packaged test module detection ([#2225](https://github.com/stranske/Workflows/issues/2225)) ([d0a03fc](https://github.com/stranske/Workflows/commit/d0a03fccf2d7417ee2f6dd1179b0ad9cf42a39c1))
* refine test helper dependency detection ([#2222](https://github.com/stranske/Workflows/issues/2222)) ([edca117](https://github.com/stranske/Workflows/commit/edca1176fcce7cbb661e8b639c6f891863d460af))
* require coverage artifacts for coverage guard run ([#2164](https://github.com/stranske/Workflows/issues/2164)) ([c3f0074](https://github.com/stranske/Workflows/commit/c3f00747347439f9bc6f023734df6f8b7aa682c9))
* require tracker identity markers ([#2050](https://github.com/stranske/Workflows/issues/2050)) ([b68d433](https://github.com/stranske/Workflows/commit/b68d433a1f21a6bf420d98ccfad0c650606febb8))
* resolve pythonpath review debt ([#2232](https://github.com/stranske/Workflows/issues/2232)) ([b5491d8](https://github.com/stranske/Workflows/commit/b5491d83a1ef746a37e085ac8a6a80dc2ad62949))
* resolve remaining sync review debt ([6d24b9a](https://github.com/stranske/Workflows/commit/6d24b9a0fd855df3bcec9c55b9fbcd5e26fce02f))
* resolve reusable CI helper checkouts to the pinned ref ([#2346](https://github.com/stranske/Workflows/issues/2346)) ([901210f](https://github.com/stranske/Workflows/commit/901210fe0b09dec38d43c0756cc34c0dd1235330))
* resolve sync helper review debt ([610531f](https://github.com/stranske/Workflows/commit/610531f9d9f2892d22ae5b67df31d05ab3435e98))
* resolve sync helper review debt ([b683275](https://github.com/stranske/Workflows/commit/b683275a9a32a1b8253fc620f9ed3c7584532322))
* resolve sync review followup markers ([c2065bd](https://github.com/stranske/Workflows/commit/c2065bdf597d9e9c08e3cb59a15cd88db4686443))
* resolve sync tracker review debt ([e863c86](https://github.com/stranske/Workflows/commit/e863c860e6d4fffdf2863adf489ae914ad6e3306))
* resolve sync tracker review debt ([bb4d1b9](https://github.com/stranske/Workflows/commit/bb4d1b95248c758f62874494bc115639ed1c7ea8))
* resolve synced API client review debt ([#2250](https://github.com/stranske/Workflows/issues/2250)) ([47cc9bb](https://github.com/stranske/Workflows/commit/47cc9bbc8365faa6f0c7869fd64c1e69a6eda20d))
* resolve synced review debt ([#2248](https://github.com/stranske/Workflows/issues/2248)) ([28ef54c](https://github.com/stranske/Workflows/commit/28ef54ccfac96ef4899536d18eb5b76f6563b29f))
* resolve synced script type hygiene ([551f804](https://github.com/stranske/Workflows/commit/551f804fa083ed5003866b4a391ded2379d05835))
* resolve synced typecheck and gate summary failures ([c989974](https://github.com/stranske/Workflows/commit/c989974d7f676d3acbb6ccaf0e667afa6aca0184))
* resolve WORKFLOWS_STEWARD from env or module location in round2_runner ([#2331](https://github.com/stranske/Workflows/issues/2331)) ([6f80da4](https://github.com/stranske/Workflows/commit/6f80da4f87b9ff818b8fbaa86cce36dbba243058))
* retain langsmith fleet rollup artifact ([#2424](https://github.com/stranske/Workflows/issues/2424)) ([4744865](https://github.com/stranske/Workflows/commit/4744865dd6e59bcbaf6e43dd8e4ae8e9b1c136ce))
* route lock-held instructions to skip in keepalive worker gate ([#2330](https://github.com/stranske/Workflows/issues/2330)) ([af245c2](https://github.com/stranske/Workflows/commit/af245c261bf995439400564d4fccb0c4e97c9f3f))
* sanitize auto-pilot LangSmith env exports ([#2125](https://github.com/stranske/Workflows/issues/2125)) ([93a6c29](https://github.com/stranske/Workflows/commit/93a6c29c9fec486356cf5dd0a01db40177708efd))
* satisfy reusable ci scope mypy ([66e29b2](https://github.com/stranske/Workflows/commit/66e29b2a304168c228987840175c7df26ad0c45f))
* satisfy reusable ci scope mypy ([06166d9](https://github.com/stranske/Workflows/commit/06166d9c0dd483d037c66304a4c5c7abbfb97776))
* satisfy sync criterion ruff lint ([72e3bb4](https://github.com/stranske/Workflows/commit/72e3bb479439dbdbe8cd015608f74b24e07aad9e))
* satisfy sync criterion ruff lint ([ec518ad](https://github.com/stranske/Workflows/commit/ec518adbf5e29242eb50617bbd7c96fb83a1b30c))
* **security:** harden dependency bot actor checks ([#2429](https://github.com/stranske/Workflows/issues/2429)) ([5025c34](https://github.com/stranske/Workflows/commit/5025c34e7da551f266a462c6b644822d98c046e4))
* **selftest:** treat skipped zero-scenario runs as a clean pass ([#2307](https://github.com/stranske/Workflows/issues/2307)) ([a2c839a](https://github.com/stranske/Workflows/commit/a2c839aa3e3541272cb988485fe6a7c3c70d853b))
* simplify embedding provider model support ([#2252](https://github.com/stranske/Workflows/issues/2252)) ([476290c](https://github.com/stranske/Workflows/commit/476290c36aed3e2138298ba6fcb571368eeeac08))
* size round-2 subprocess timeout to full multi-turn budget ([#2334](https://github.com/stranske/Workflows/issues/2334)) ([8eb8a86](https://github.com/stranske/Workflows/commit/8eb8a86f78937299d69cc95504a1973c6f57d58f)), closes [#2326](https://github.com/stranske/Workflows/issues/2326)
* skip trip-planner vendored node modules sync ([#1969](https://github.com/stranske/Workflows/issues/1969)) ([809ee94](https://github.com/stranske/Workflows/commit/809ee94a1e15f0f65008fd6b2c838c22cb75559a))
* spawn agent in new session and use killpg to terminate process group ([#2333](https://github.com/stranske/Workflows/issues/2333)) ([6e7d3ab](https://github.com/stranske/Workflows/commit/6e7d3ab4465a0bdad12a9e46e10d4f43321fa108))
* sync gate summary helper to consumers ([#2427](https://github.com/stranske/Workflows/issues/2427)) ([dc55958](https://github.com/stranske/Workflows/commit/dc55958f8d7dd9eae35af202193df0d24be23eb0))
* sync integration dev tool pins ([#2436](https://github.com/stranske/Workflows/issues/2436)) ([f1babd5](https://github.com/stranske/Workflows/commit/f1babd519099c6705513b7b057b4fb72be45c013))
* sync reference pack helper to consumers ([d157bc1](https://github.com/stranske/Workflows/commit/d157bc1d800b30bf9b0da3d2927da1176342ed70))
* sync reference pack helper to consumers ([d2051ad](https://github.com/stranske/Workflows/commit/d2051ad8b2f401a0d313668e25d9ab3435611d26))
* **sync:** keep Template create-only workflows current ([a4968aa](https://github.com/stranske/Workflows/commit/a4968aaf2fff456b333f4874cd94e3f8b796ffa1))
* **sync:** manage docs/SETUP_CHECKLIST.md via the consumer sync manifest ([#2168](https://github.com/stranske/Workflows/issues/2168)) ([6c539be](https://github.com/stranske/Workflows/commit/6c539bea3232ae494d4d23f623a46ee5331965ad))
* **sync:** retire legacy consumer orchestrator ([#2163](https://github.com/stranske/Workflows/issues/2163)) ([08607f6](https://github.com/stranske/Workflows/commit/08607f6553ee4b376326c59385f0164b9c6f20f1))
* **templates:** add error_classifier.js to sparse-checkout in 5 consumer workflows ([#2398](https://github.com/stranske/Workflows/issues/2398)) ([07e521b](https://github.com/stranske/Workflows/commit/07e521b5044e75c746fbee37c8fc354ff083ecaf))
* **template:** unblock consumer-repo bootstrap (default_workflow_permissions, ci.yml pull_request trigger, guard allowlist) ([#2157](https://github.com/stranske/Workflows/issues/2157)) ([fe0dbbb](https://github.com/stranske/Workflows/commit/fe0dbbbbb2378c1f1cf22640d24ede4531ee84f7))
* type ci triage llm client ([#2437](https://github.com/stranske/Workflows/issues/2437)) ([7267107](https://github.com/stranske/Workflows/commit/726710701c872f70fb6d5325816e7ec862089097))
* unblock app baseline kit typecheck ([#2215](https://github.com/stranske/Workflows/issues/2215)) ([b902b42](https://github.com/stranske/Workflows/commit/b902b42fb1c8f19fcd1312115f23807508bc90f5))
* unblock dev version sync freshness reporting ([#1974](https://github.com/stranske/Workflows/issues/1974)) ([f9dbb10](https://github.com/stranske/Workflows/commit/f9dbb105cb3a639f83224500489fb7eb93155a2c))
* unblock renovate workflow updates ([#2426](https://github.com/stranske/Workflows/issues/2426)) ([dc781a8](https://github.com/stranske/Workflows/commit/dc781a85f1c12baa089f264e7fb25ea06b690857))
* unblock sync template gate failures ([#2217](https://github.com/stranske/Workflows/issues/2217)) ([6c97b27](https://github.com/stranske/Workflows/commit/6c97b27fb653923bd430cdd0f35ffdc27d00d95f))
* use canonical setup checklist maintenance link ([#2216](https://github.com/stranske/Workflows/issues/2216)) ([e2f4fde](https://github.com/stranske/Workflows/commit/e2f4fde21ac787772c8e9f4f8e551498bc543ade))
* use local eligibility action in workflows ([#2116](https://github.com/stranske/Workflows/issues/2116)) ([c5924e6](https://github.com/stranske/Workflows/commit/c5924e6ede6ca3e151e5d24dd09bd3986d9d0483))
* **verifier:** floor verdict at CONCERNS when CI failed on merge commit ([#2271](https://github.com/stranske/Workflows/issues/2271)) ([ec5fd58](https://github.com/stranske/Workflows/commit/ec5fd5862013c03c29f16e36d91bee45807f690a))
* **verifier:** include retry classifier in sparse checkouts ([c5ae1f5](https://github.com/stranske/Workflows/commit/c5ae1f5f7370504f74ee475b197117cb1824c739))
* **verifier:** pass checked PR number to reusable run ([e44246e](https://github.com/stranske/Workflows/commit/e44246ec1cdcfdccaf8c5e28ef7f42b87dce0ad4))
* **workflows:** error_classifier.js in root sparse-checkouts (+ green up the two pre-existing CI failures) ([#2402](https://github.com/stranske/Workflows/issues/2402)) ([494a262](https://github.com/stranske/Workflows/commit/494a2620485b7c18b3b77be62e329bb8504825d6))

## [1.4.0](https://github.com/stranske/Workflows/compare/v1.3.0...v1.4.0) (2026-06-17)


### Features

* **#2336:** add agent-stub garbage collector (prune_agent_stubs.py + maint-84) ([#2339](https://github.com/stranske/Workflows/issues/2339)) ([e43b361](https://github.com/stranske/Workflows/commit/e43b36147923303e27daca30d13ff2f8a0dbf8a4))
* add agent-event-eligibility composite action ([8c7c215](https://github.com/stranske/Workflows/commit/8c7c215cc2a88605684e357d7a53443dc07dcb3a))
* add artifact-cache composite action ([154d5a2](https://github.com/stranske/Workflows/commit/154d5a2e45a4d5428f4545d448a0d7a23a25e1fe))
* add deterministic docs-drift detector (scripts/check_docs_drift.py) ([#2416](https://github.com/stranske/Workflows/issues/2416)) ([c38cdd6](https://github.com/stranske/Workflows/commit/c38cdd6a0b27c60c9adf3d6ea3d2640084048d59))
* add issue-pr-context-assembly helper with token budget caps ([b0a0bc9](https://github.com/stranske/Workflows/commit/b0a0bc9eb5665d3013640157ccdd435eaf73e7bb))
* add path-classifier action ([#2000](https://github.com/stranske/Workflows/issues/2000)) ([c914b9a](https://github.com/stranske/Workflows/commit/c914b9ae05583862a9dcfad5982b4a754889852d))
* add release-please for automated releases ([#2408](https://github.com/stranske/Workflows/issues/2408)) ([4e380d1](https://github.com/stranske/Workflows/commit/4e380d18ed1825156ed6a308a5de3547f3ea47f2))
* add reusable-ci-scope helper for changed-input scenario selection ([6f8c388](https://github.com/stranske/Workflows/commit/6f8c388ef96a8275e101ac71d220dedcb10fe740))
* add Semgrep CE security scan (health-52-semgrep.yml) ([#2375](https://github.com/stranske/Workflows/issues/2375)) ([165f019](https://github.com/stranske/Workflows/commit/165f019bcc2bb4855dac00a7b39681ea3517f6c3))
* add shared runner library for prompt assembly + dispatch debounce ([#2024](https://github.com/stranske/Workflows/issues/2024)) ([cd18b3e](https://github.com/stranske/Workflows/commit/cd18b3e761d6483ec96a1d05a17b4712e5bb0ae3))
* add shared verifier config module ([#2038](https://github.com/stranske/Workflows/issues/2038)) ([7952540](https://github.com/stranske/Workflows/commit/7952540763fe342531e91b73eec1aea25eb28cde))
* add state-fingerprint shared helper for unchanged-state skip ([#1998](https://github.com/stranske/Workflows/issues/1998)) ([ac4b539](https://github.com/stranske/Workflows/commit/ac4b539c324c54ee8b53b0b57be389ee700413da))
* add sync-tracker-state shared library ([7e0c7ee](https://github.com/stranske/Workflows/commit/7e0c7eea16fe30b52124d75c86402616f747e242))
* add sync-tracker-state shared library ([89af857](https://github.com/stranske/Workflows/commit/89af8579f88c3ff7522780eb0ac85caf15d6f8d8))
* **agents:** add Cursor as a keepalive coding agent ([#2317](https://github.com/stranske/Workflows/issues/2317)) ([c505126](https://github.com/stranske/Workflows/commit/c50512601f8511951f2f8cb6549f8f33c94ec3b1))
* **agents:** wire agent:cursor into the autofix loop (Phase 1b) ([#2321](https://github.com/stranske/Workflows/issues/2321)) ([dbd9985](https://github.com/stranske/Workflows/commit/dbd998579752c0e06f4a429c418969c25430543e))
* **baseline-kit:** JSON/API response snapshot helper (api-snapshot modality) ([#2207](https://github.com/stranske/Workflows/issues/2207)) ([ea8ab51](https://github.com/stranske/Workflows/commit/ea8ab51fe05adb11087c29d0c669814ee50c39c9))
* **ci:** add maint-48 monthly docs-drift audit (seeds a scoped lane-actionable issue) ([#2367](https://github.com/stranske/Workflows/issues/2367)) ([d802198](https://github.com/stranske/Workflows/commit/d802198778bbfecf87904dbf1b4f079cf535959c))
* **ci:** add OpenSSF Scorecard report-only workflow ([#2376](https://github.com/stranske/Workflows/issues/2376)) ([#2377](https://github.com/stranske/Workflows/issues/2377)) ([d901069](https://github.com/stranske/Workflows/commit/d901069f322190b50a2b13540f539baadb267dc2))
* **ci:** add reusable cross-repo smoke workflow ([#2378](https://github.com/stranske/Workflows/issues/2378)) ([036af6c](https://github.com/stranske/Workflows/commit/036af6c05ac4d2f70e87bbd55c3cbaf2e8720220))
* extract auto-pilot transition logic ([#2051](https://github.com/stranske/Workflows/issues/2051)) ([a7bea98](https://github.com/stranske/Workflows/commit/a7bea98803b51d5354f6aac1111c71c5c0373ec7))
* **keepalive:** enforce pause/needs-human guardrails in the loop + level-based sweep ([#2267](https://github.com/stranske/Workflows/issues/2267)) ([#2283](https://github.com/stranske/Workflows/issues/2283)) ([b27df78](https://github.com/stranske/Workflows/commit/b27df78d2b5f28b833f1feefacd91a49d6d5ffeb))
* **maint:** automate fresh-consumer bootstrap GitHub-settings toggles ([#2170](https://github.com/stranske/Workflows/issues/2170)) ([#2171](https://github.com/stranske/Workflows/issues/2171)) ([31cd968](https://github.com/stranske/Workflows/commit/31cd968f3afaf9dc5d72de35afc59ce5b5fff36f))
* register stranske/learning-management-system as first-party consumer ([#2156](https://github.com/stranske/Workflows/issues/2156)) ([a0354c3](https://github.com/stranske/Workflows/commit/a0354c32b35a7c8650a0c5a68cd6775560a794d5))
* **repo-review:** cycle-bind blanket approvals (stale-feedback guard) ([#2272](https://github.com/stranske/Workflows/issues/2272) core) ([#2285](https://github.com/stranske/Workflows/issues/2285)) ([d2488e5](https://github.com/stranske/Workflows/commit/d2488e56fd4cb6838155c05453c6892d300f528b))
* **test:** add bot comment handler fixture coverage ([#2047](https://github.com/stranske/Workflows/issues/2047)) ([9bea92b](https://github.com/stranske/Workflows/commit/9bea92b2a0820719f459e751a448736a1e264704))
* **test:** add contract fixtures for reusable-10-ci-python inputs and artifacts ([#2055](https://github.com/stranske/Workflows/issues/2055)) ([63dc635](https://github.com/stranske/Workflows/commit/63dc635bdd6f9efdcfa44b7f790838004157119b))
* **test:** add fixture coverage for maint-50 tool-version parsing ([#2054](https://github.com/stranske/Workflows/issues/2054)) ([7364038](https://github.com/stranske/Workflows/commit/7364038c84ca597d9d0c8d068e926ba77bc651fd))
* **test:** add issue intake import fixtures ([#2053](https://github.com/stranske/Workflows/issues/2053)) ([6f96675](https://github.com/stranske/Workflows/commit/6f966752317b523305d36dbc3422353852cbef78))
* validate agent registry capacity blocks ([#2353](https://github.com/stranske/Workflows/issues/2353)) ([7d01d66](https://github.com/stranske/Workflows/commit/7d01d669128891cc3257da98e0098752b8a3dd80))
* wire agent-event-eligibility into 8 event-no-op-gate workflows ([#2003](https://github.com/stranske/Workflows/issues/2003)) ([6132c28](https://github.com/stranske/Workflows/commit/6132c28b6a9daef62e4a36f5abda716b1be67b48))
* wire artifact-cache into workflows ([#2042](https://github.com/stranske/Workflows/issues/2042)) ([ba538b0](https://github.com/stranske/Workflows/commit/ba538b0ef3c6f5a323c2fc8ff1ce633b1de25a71))
* wire issue-pr-context-assembly into 5 workflows ([#2026](https://github.com/stranske/Workflows/issues/2026)) ([fdb4c0f](https://github.com/stranske/Workflows/commit/fdb4c0f7ba1b54b7965212c3d27796a8bd640e99))
* wire path-classifier into 4 first-party CI gate workflows (Workflows-side) ([#2001](https://github.com/stranske/Workflows/issues/2001)) ([0e0674d](https://github.com/stranske/Workflows/commit/0e0674d28914e6aab3b434619a8a1d9eecdce149))
* wire reusable-ci-scope into 4 reusable-CI workflows ([#2043](https://github.com/stranske/Workflows/issues/2043)) ([c5c29ac](https://github.com/stranske/Workflows/commit/c5c29acf03a96b7f81ed5919b5d646d33f52e929))
* wire runner library into workflows ([#2027](https://github.com/stranske/Workflows/issues/2027)) ([f12a97b](https://github.com/stranske/Workflows/commit/f12a97b1bbbe684b20eb07c892100b63ce4e38b0))
* wire shared verifier config ([#2041](https://github.com/stranske/Workflows/issues/2041)) ([6bfb733](https://github.com/stranske/Workflows/commit/6bfb733d277a8132c5f1b2b98a77740c2906400e))
* wire state-fingerprint into 6 unchanged-state-skip workflows ([#2002](https://github.com/stranske/Workflows/issues/2002)) ([98f18b8](https://github.com/stranske/Workflows/commit/98f18b8cb57e94ee34ed9a00344a1e3d8a02abd2))
* wire sync-tracker-state library into sync workflows ([#2025](https://github.com/stranske/Workflows/issues/2025)) ([129cfc0](https://github.com/stranske/Workflows/commit/129cfc00ee80ee14ca0860e7fe1a573435653ebc))


### Bug Fixes

* add artifact cache consumer template ([f870067](https://github.com/stranske/Workflows/commit/f87006724d2e6f588038d315f4d3ea23bf00c16d))
* add artifact cache consumer template ([ada487e](https://github.com/stranske/Workflows/commit/ada487ed1410dc7a0fcb395186504cf08971880b))
* address Collab Admin sync review blockers ([8ac4b6f](https://github.com/stranske/Workflows/commit/8ac4b6f73d03ff7d98bd126c20e52e574c38a946))
* address consumer sync review feedback ([9c68799](https://github.com/stranske/Workflows/commit/9c687996e48384e41529dbffb25ac37d0d14f63c))
* address current sync review blockers ([d9a92a4](https://github.com/stranske/Workflows/commit/d9a92a4ff0545eff99b7bf7aada93c6cfbbfaea6))
* address current sync review blockers ([38d53d3](https://github.com/stranske/Workflows/commit/38d53d35018cab2c6352ce5910ec0d2514b45f55))
* address final sync review debt ([#2069](https://github.com/stranske/Workflows/issues/2069)) ([b944e1c](https://github.com/stranske/Workflows/commit/b944e1c6ae70e10fbc612d543957e524b09785fc))
* address refreshed sync review blockers ([#1945](https://github.com/stranske/Workflows/issues/1945)) ([f896bcb](https://github.com/stranske/Workflows/commit/f896bcbf71356eb95128062f53c1a8ccd7bae9d5))
* address replacement sync review blockers ([#2060](https://github.com/stranske/Workflows/issues/2060)) ([e09cfbb](https://github.com/stranske/Workflows/commit/e09cfbb411eabab32448e148ba491675d40e0f22))
* address replacement sync review debt ([3990dcb](https://github.com/stranske/Workflows/commit/3990dcbc47af3ddf1528d69373776744e8cf880c))
* address replacement sync review debt ([12c598a](https://github.com/stranske/Workflows/commit/12c598ad5be15b7e08da0eb44182978e8d0cf87a))
* address sync helper review debt ([50ad3bc](https://github.com/stranske/Workflows/commit/50ad3bca0d53b081e743f2603444ed2888d692e6))
* address sync helper review debt ([45e0058](https://github.com/stranske/Workflows/commit/45e00580ea8e59626e59dea71b0a41bb84959512))
* address sync review automation debt ([#2062](https://github.com/stranske/Workflows/issues/2062)) ([1339094](https://github.com/stranske/Workflows/commit/1339094087e2552adb4be8fc19391a65f6a6dc25))
* address sync review blockers ([#2058](https://github.com/stranske/Workflows/issues/2058)) ([2f3ae1d](https://github.com/stranske/Workflows/commit/2f3ae1dfdacf716ca9d39be9cc05160190765bf0))
* address sync review blockers ([#2059](https://github.com/stranske/Workflows/issues/2059)) ([8b12c11](https://github.com/stranske/Workflows/commit/8b12c11376e4c87f0f3def88c8b34c302d5c4b5a))
* address sync review feedback ([a3b2043](https://github.com/stranske/Workflows/commit/a3b2043b02fb08f2c1dc60f62ff168ea2509cf5e))
* address sync review feedback ([c8253fb](https://github.com/stranske/Workflows/commit/c8253fbc3e10f8a3a74e1b79dce7dd05b54caf80))
* address sync review feedback ([b975c90](https://github.com/stranske/Workflows/commit/b975c900bcb4fa40d9ab04ad6cf78485f7933469))
* address sync review follow-ups ([#2119](https://github.com/stranske/Workflows/issues/2119)) ([f3098b7](https://github.com/stranske/Workflows/commit/f3098b759f619007b4850f52956ef7525273f651))
* address sync review followups ([#2063](https://github.com/stranske/Workflows/issues/2063)) ([be246c1](https://github.com/stranske/Workflows/commit/be246c17ba7041107c4a0fc5c4cf6e6ccaf46505))
* address sync review helper feedback ([#2040](https://github.com/stranske/Workflows/issues/2040)) ([5f2cdce](https://github.com/stranske/Workflows/commit/5f2cdcefbc90142e95a564351f84900315915214))
* address sync review rerun blockers ([598469d](https://github.com/stranske/Workflows/commit/598469d200e8498c131c169d7d319abeaa2c4036))
* address sync review rerun blockers ([186176a](https://github.com/stranske/Workflows/commit/186176ae9398873d41e1bc1781aade98b93ccfbc))
* address sync review source blockers ([#1940](https://github.com/stranske/Workflows/issues/1940)) ([3546ba5](https://github.com/stranske/Workflows/commit/3546ba58036e097e10202e05d49ac20ca6d860d5))
* address sync review source context regressions ([#1957](https://github.com/stranske/Workflows/issues/1957)) ([aae9aaf](https://github.com/stranske/Workflows/commit/aae9aaf0f5abb9041cdf29cd628d89bc53addd73))
* address sync source review blockers ([#1941](https://github.com/stranske/Workflows/issues/1941)) ([e8b35a3](https://github.com/stranske/Workflows/commit/e8b35a3c9216220c2f00dd01de6803798c9785f8))
* align autofix tool pin ownership ([#1971](https://github.com/stranske/Workflows/issues/1971)) ([f185e71](https://github.com/stranske/Workflows/commit/f185e71e4672169088c37a5a16132587045a21ba))
* align weekly metrics review contracts ([31af196](https://github.com/stranske/Workflows/commit/31af196c0530471372ed3ce6c5740caba0bf40fb))
* allow post ci summary path execution ([a03c6ff](https://github.com/stranske/Workflows/commit/a03c6ff48a237a1725df2f34ed0a44d978e70e41))
* allow post ci summary path execution ([5e0c177](https://github.com/stranske/Workflows/commit/5e0c177293ff5e0e67f28a8a96e34b512bd2952f))
* **app-baseline-kit:** ship PEP 561 py.typed marker ([#2204](https://github.com/stranske/Workflows/issues/2204)) ([13f9488](https://github.com/stranske/Workflows/commit/13f94883220bbfb0ca69a4666fb44a49e0ae8172))
* **autofix:** remove invalid workflow_job trigger from consumer template ([#2111](https://github.com/stranske/Workflows/issues/2111)) ([9c0b8fe](https://github.com/stranske/Workflows/commit/9c0b8fe56a3ae867ab8b704675ed1c6f4e683a56))
* avoid packaged test submodule masking ([29b5a38](https://github.com/stranske/Workflows/commit/29b5a38c8206e6de9b2f054744252ef885ad61c2))
* **backplane:** conformance gate skips on missing run envelope ([a16f3c4](https://github.com/stranske/Workflows/commit/a16f3c41e0ce8d22a42711c0dbf7a757599411db))
* bound coverage guard artifact discovery ([#2166](https://github.com/stranske/Workflows/issues/2166)) ([f264f8f](https://github.com/stranske/Workflows/commit/f264f8f4d2e56d46597f6eb9d404ff8153108476))
* bump claude code review action ([#2084](https://github.com/stranske/Workflows/issues/2084)) ([3365ea9](https://github.com/stranske/Workflows/commit/3365ea99cf254fdbe7ec244041a32209cbf42dd9))
* bump claude code review action ([#2147](https://github.com/stranske/Workflows/issues/2147)) ([8748c0b](https://github.com/stranske/Workflows/commit/8748c0b2c7e5854627469cc9073bae160c596fc7))
* bump Codex CLI for gpt-5.5 runs ([e84cd3d](https://github.com/stranske/Workflows/commit/e84cd3dbfc1af85333e6956c4b1f8186f0b7dafa))
* bump shared consumer workflow actions ([#2146](https://github.com/stranske/Workflows/issues/2146)) ([42b3291](https://github.com/stranske/Workflows/commit/42b3291c7a2f2d4b42c7e86116f319ca7d758170))
* bump shared llm dependency pins ([#2149](https://github.com/stranske/Workflows/issues/2149)) ([a450c06](https://github.com/stranske/Workflows/commit/a450c067ee36f630e3c12f45f932ea1cabea9cfc))
* bump synced Claude Code action pin ([#1970](https://github.com/stranske/Workflows/issues/1970)) ([05403e0](https://github.com/stranske/Workflows/commit/05403e0d20069547296171cad4951f8a9b815c1c))
* bump workflow llm anthropic pin ([#2061](https://github.com/stranske/Workflows/issues/2061)) ([7305a59](https://github.com/stranske/Workflows/commit/7305a59b70c54dc97b06bf328e5dd5a6a807e318))
* carry forward sync review followups ([#2117](https://github.com/stranske/Workflows/issues/2117)) ([aa5fca7](https://github.com/stranske/Workflows/commit/aa5fca74c8cf97d74d6847359c580925402f1080))
* centralize checklist placeholder handling ([75c8462](https://github.com/stranske/Workflows/commit/75c8462e543d885f5a398a6d2e47d0767dd61018))
* clarify embedding provider import errors ([4f80749](https://github.com/stranske/Workflows/commit/4f80749627cee044886040427f6f0b1a6a1dbd8a))
* clear stale human blockers on keepalive success ([b01968e](https://github.com/stranske/Workflows/commit/b01968e878c83c83c949e894de5c64c0b4bfb48b))
* close remaining sync review debt ([#2065](https://github.com/stranske/Workflows/issues/2065)) ([bbb552d](https://github.com/stranske/Workflows/commit/bbb552da057ae61d4473d43c4e9305cbed1aabf2))
* collect priority weekly artifacts from producers ([#1946](https://github.com/stranske/Workflows/issues/1946)) ([559c763](https://github.com/stranske/Workflows/commit/559c76326138b8e3fc9720d212747bbe2556ea3f))
* complete metrics NDJSON parser consolidation ([7d1021d](https://github.com/stranske/Workflows/commit/7d1021db9485662bc1bec8db77a43a4229f7773a))
* consolidate 4 local _read_ndjson copies to canonical ndjson_parser ([#2340](https://github.com/stranske/Workflows/issues/2340)) ([c850cbf](https://github.com/stranske/Workflows/commit/c850cbf57ac1f2fa6808cc2ba54c0fa3823523d8))
* count LangSmith trace URL coverage ([#2124](https://github.com/stranske/Workflows/issues/2124)) ([a616da4](https://github.com/stranske/Workflows/commit/a616da4b1f32ae745f1fc2e12da7c7f4cabf5960))
* **cursor:** default cursor-agent to --model auto (stop gpt-5.5 Max API burn) ([#2381](https://github.com/stranske/Workflows/issues/2381)) ([4afc44f](https://github.com/stranske/Workflows/commit/4afc44f33f046597179d66097473897bc05d732f))
* **deps:** regenerate stale requirements.lock + reconcile pytest pin ([#2404](https://github.com/stranske/Workflows/issues/2404)) ([4e5f6fa](https://github.com/stranske/Workflows/commit/4e5f6fa38b5a6dc56656b5b1079d97229b549ad8))
* detect workflow sync feedback context ([#2032](https://github.com/stranske/Workflows/issues/2032)) ([8226332](https://github.com/stranske/Workflows/commit/8226332fd9e28145d7c2440ec3a464357a3901f4))
* dispose draft keepalive PRs ([42dcbe8](https://github.com/stranske/Workflows/commit/42dcbe8341656e395a224af981a22d19feb5f50f))
* dispose draft keepalive PRs ([7b0d88b](https://github.com/stranske/Workflows/commit/7b0d88bf8097cf85faf58f62ce3fc123a6f945b3))
* **docs:** register agents-keepalive-sweep.yml in workflow inventories + EXPECTED_NAMES ([#2286](https://github.com/stranske/Workflows/issues/2286)) ([c22c889](https://github.com/stranske/Workflows/commit/c22c889a637275fb101de7bceee332b0e2490100))
* drop placeholder checklist rows ([f6cea45](https://github.com/stranske/Workflows/commit/f6cea4550208687bf62561c35d186840f09b7e82))
* enforce Health 74 template drift guard ([#2358](https://github.com/stranske/Workflows/issues/2358)) ([88d7850](https://github.com/stranske/Workflows/commit/88d785032302e8cc663cd096f5bea47a85f403b7)), closes [#2344](https://github.com/stranske/Workflows/issues/2344)
* fall back to assembled claude prompt path ([#2067](https://github.com/stranske/Workflows/issues/2067)) ([84e7196](https://github.com/stranske/Workflows/commit/84e71963921e3e703f7e07fb90e991f7a3a6b205))
* finaliseSkip writes skip-count marker comment (issue [#2325](https://github.com/stranske/Workflows/issues/2325)) ([#2332](https://github.com/stranske/Workflows/issues/2332)) ([b5a326b](https://github.com/stranske/Workflows/commit/b5a326b0516f3c3b6b3773406208f2c5698143d9))
* group runtime dependency bumps ([7c07a3a](https://github.com/stranske/Workflows/commit/7c07a3ada881a542e10d94247013975f4889a854))
* group workflow llm dependency pins ([#2083](https://github.com/stranske/Workflows/issues/2083)) ([c6f2c49](https://github.com/stranske/Workflows/commit/c6f2c49d13a000bc69b9f7015ce80566cddc083b))
* **guard:** allow Wave 0 deprecated-workflow removals through Health 45 guard ([#2007](https://github.com/stranske/Workflows/issues/2007)) ([9a87e88](https://github.com/stranske/Workflows/commit/9a87e88315550c8f246817bb77e665f6d6c9d267))
* harden issue PR context marker decoding ([fd74ac9](https://github.com/stranske/Workflows/commit/fd74ac90fc51c23d4df0b7666622c6ac2688dbcb))
* harden pytest config discovery ([#2227](https://github.com/stranske/Workflows/issues/2227)) ([2a89714](https://github.com/stranske/Workflows/commit/2a89714b84903864def14a373de040147089c63d))
* harden pytest config pythonpath detection ([#2231](https://github.com/stranske/Workflows/issues/2231)) ([60ddb56](https://github.com/stranske/Workflows/commit/60ddb5615a7f1eabce1c5a52e3d0ee6df96ce1c3))
* harden sync review context storage ([3ec58b7](https://github.com/stranske/Workflows/commit/3ec58b79c2d54b0c3c13b9ba64ddc05fb541af17))
* harden sync review source fixes ([3156439](https://github.com/stranske/Workflows/commit/3156439a64571bde3e8a9ba655fb2b00b92a0849))
* harden synced dependency tooling ([08efd8a](https://github.com/stranske/Workflows/commit/08efd8ad97f9040a2db12c9167fda66648e30693))
* harden synced metrics parser ([5646eec](https://github.com/stranske/Workflows/commit/5646eec72d8a26c1bb053d602c977153c74cfadc))
* harden synced metrics parser ([4590511](https://github.com/stranske/Workflows/commit/459051114fd11b1a930ea04d0344e69dbad7f359))
* harden synced runner helpers ([#2044](https://github.com/stranske/Workflows/issues/2044)) ([2e359bb](https://github.com/stranske/Workflows/commit/2e359bbf806cd2871d608dc10475e3b2d2d81dcb))
* harden tracker matching and eligibility checkout ([#2121](https://github.com/stranske/Workflows/issues/2121)) ([40d5594](https://github.com/stranske/Workflows/commit/40d5594478a15aaa02c86d80d17ab5a243b0a7c6))
* **health-74:** re-baseline 7 stale template-drift allowlist entries ([#2397](https://github.com/stranske/Workflows/issues/2397)) ([f6378d5](https://github.com/stranske/Workflows/commit/f6378d53a36192ee1a17c9588be7c67a5b5df18c))
* ignore test helper modules in dependency sync ([#2221](https://github.com/stranske/Workflows/issues/2221)) ([221a83f](https://github.com/stranske/Workflows/commit/221a83f7799169d25da52aff4e26b1c82b103bd4))
* include manifest path in contract load errors ([#2218](https://github.com/stranske/Workflows/issues/2218)) ([0833781](https://github.com/stranske/Workflows/commit/083378150435ce77df939ce9d3a5274029084ccf))
* infer agent from branch before falling back to default ([91fda11](https://github.com/stranske/Workflows/commit/91fda1154140ed40fc5d195fe4c1e406e5263e72))
* **integration:** sync pytest template pin ([#2432](https://github.com/stranske/Workflows/issues/2432)) ([c9890a4](https://github.com/stranske/Workflows/commit/c9890a41ccd38bb89c0bdd3bf776c77d6f707d20))
* **issue-pr-context:** floor token estimate at chars/4 to honor budget on compressible inputs ([#2035](https://github.com/stranske/Workflows/issues/2035)) ([14712a7](https://github.com/stranske/Workflows/commit/14712a74486e8cc0325e7a818896dd75b32865ec))
* keep autofix pins out of template sync ([4a242d0](https://github.com/stranske/Workflows/commit/4a242d0dee51ed00e3a271e3441af475ffbb0597))
* keep OpenAI embedding api key runtime-compatible ([d6671de](https://github.com/stranske/Workflows/commit/d6671de8acc0e2116ff750242503d71abeed5e5f))
* keep OpenAI embedding api key runtime-compatible ([ed2b6d1](https://github.com/stranske/Workflows/commit/ed2b6d12b00eb2ba419ca562744195e03132f44b))
* keep OpenAI embedding key typed ([dac84c9](https://github.com/stranske/Workflows/commit/dac84c9ea5fb5a3269de9ce10caa134d16f57886))
* keep packaged test helper detection ([f375fd1](https://github.com/stranske/Workflows/commit/f375fd1c92f6cb0569f4c793dd1885eb49e698f2))
* keep synced metrics script self-contained ([6456318](https://github.com/stranske/Workflows/commit/6456318693452d93e6e4be49edb4f82ba62e883a))
* keep synced metrics script self-contained ([ca668dd](https://github.com/stranske/Workflows/commit/ca668dd1d60b54742ef3a94edfa96b7ef857e648))
* keepalive no-checklist handling + state-fingerprint 401/403 fallback ([#2010](https://github.com/stranske/Workflows/issues/2010)) ([3e95db2](https://github.com/stranske/Workflows/commit/3e95db222c008dacb5eedb7f74d5c6c288bf494b))
* **keepalive:** bound completed run-cap lookback ([#2322](https://github.com/stranske/Workflows/issues/2322)) ([0af9af7](https://github.com/stranske/Workflows/commit/0af9af7babd27ce1c5e3664149f610b83f9e12f6))
* **keepalive:** honor dry-run for post-work mutations ([#2269](https://github.com/stranske/Workflows/issues/2269)) ([#2293](https://github.com/stranske/Workflows/issues/2293)) ([d82b31b](https://github.com/stranske/Workflows/commit/d82b31b2a72d33635fda5c9f456f2decd8c78dff))
* **keepalive:** normaliseConfig preserves verifier_agent / progress_review_threshold / complete_gate_failure_rounds ([#2329](https://github.com/stranske/Workflows/issues/2329)) ([72e7551](https://github.com/stranske/Workflows/commit/72e75514601b68e2e8c7105c987d31da8bc5db4c))
* **langsmith:** stop zero-signal dashboard churn ([#2273](https://github.com/stranske/Workflows/issues/2273)) ([f5fcb08](https://github.com/stranske/Workflows/commit/f5fcb088dbca9cadd5ac0292e8b1dcfc0fc10ee0))
* **maint-65:** add idempotent label docs sync tests ([#1992](https://github.com/stranske/Workflows/issues/1992)) ([d5fd721](https://github.com/stranske/Workflows/commit/d5fd721f4039f5c4222cf03167d6db358560a3cc))
* **maint-69:** open ops issue on sync failure ([#1977](https://github.com/stranske/Workflows/issues/1977)) ([256b29c](https://github.com/stranske/Workflows/commit/256b29ca07a2b8fd6f566f55097eabb674457f5b))
* **maint:** use published action versions in bootstrap workflow ([edf3125](https://github.com/stranske/Workflows/commit/edf3125455a1241f22f19042d43f2944144920f1))
* narrow workflow sync acceptance markers ([68841e0](https://github.com/stranske/Workflows/commit/68841e01bead5fe8d60e9fb4270b8865cb9def5f))
* narrow workflow sync acceptance markers ([01a009b](https://github.com/stranske/Workflows/commit/01a009b5d156fa17216d00d616909020fe69299e))
* pass OpenAI embeddings api key as SecretStr ([7761664](https://github.com/stranske/Workflows/commit/77616646727b5ff8a96e3ce74a8f19ecaff71502))
* pass OpenAI embeddings api key as SecretStr ([aa6f19a](https://github.com/stranske/Workflows/commit/aa6f19a0022e396aa2131cc4a78d77dcbfe320f6))
* pass OpenAI embeddings api key as string ([#2255](https://github.com/stranske/Workflows/issues/2255)) ([ee3ef5a](https://github.com/stranske/Workflows/commit/ee3ef5a07526baae974431e9fd40ad4a32895ed9))
* pass OpenAI embeddings api key correctly ([#2253](https://github.com/stranske/Workflows/issues/2253)) ([220e4d5](https://github.com/stranske/Workflows/commit/220e4d503270402f9ab647f40359b9ea770308d9))
* pass PR number to fingerprint persistence ([8daf535](https://github.com/stranske/Workflows/commit/8daf535b83dba502dfd0a290417f4856456bb536))
* pin reusable ci workflows checkout ref ([#2068](https://github.com/stranske/Workflows/issues/2068)) ([1495e2d](https://github.com/stranske/Workflows/commit/1495e2d71e292708d5b41da7cb6cec4f8f806ebd))
* prefer gpt-5.5 for chatgpt codex runs ([#2239](https://github.com/stranske/Workflows/issues/2239)) ([b88c06d](https://github.com/stranske/Workflows/commit/b88c06d19ecf49c441a01560aae61fe10a679b50))
* preserve label-only tracker matching ([#2120](https://github.com/stranske/Workflows/issues/2120)) ([f5e74e0](https://github.com/stranske/Workflows/commit/f5e74e0f1cdf95e8d237d12cdc63bbf53f1f6439))
* preserve metrics after partial parse errors ([44d51b7](https://github.com/stranske/Workflows/commit/44d51b72f58af2242821fae89108ea2c8d4d2d2c))
* preserve metrics after partial parse errors ([088fd4f](https://github.com/stranske/Workflows/commit/088fd4f8bd40479ac83452833a7442a4e4f30eb8))
* read pytest pythonpath configs ([#2226](https://github.com/stranske/Workflows/issues/2226)) ([1889240](https://github.com/stranske/Workflows/commit/18892408ec48b75a020f49435add3abec4be57c0))
* refine packaged test module detection ([#2225](https://github.com/stranske/Workflows/issues/2225)) ([d0a03fc](https://github.com/stranske/Workflows/commit/d0a03fccf2d7417ee2f6dd1179b0ad9cf42a39c1))
* refine test helper dependency detection ([#2222](https://github.com/stranske/Workflows/issues/2222)) ([edca117](https://github.com/stranske/Workflows/commit/edca1176fcce7cbb661e8b639c6f891863d460af))
* require coverage artifacts for coverage guard run ([#2164](https://github.com/stranske/Workflows/issues/2164)) ([c3f0074](https://github.com/stranske/Workflows/commit/c3f00747347439f9bc6f023734df6f8b7aa682c9))
* require tracker identity markers ([#2050](https://github.com/stranske/Workflows/issues/2050)) ([b68d433](https://github.com/stranske/Workflows/commit/b68d433a1f21a6bf420d98ccfad0c650606febb8))
* resolve pythonpath review debt ([#2232](https://github.com/stranske/Workflows/issues/2232)) ([b5491d8](https://github.com/stranske/Workflows/commit/b5491d83a1ef746a37e085ac8a6a80dc2ad62949))
* resolve remaining sync review debt ([6d24b9a](https://github.com/stranske/Workflows/commit/6d24b9a0fd855df3bcec9c55b9fbcd5e26fce02f))
* resolve reusable CI helper checkouts to the pinned ref ([#2346](https://github.com/stranske/Workflows/issues/2346)) ([901210f](https://github.com/stranske/Workflows/commit/901210fe0b09dec38d43c0756cc34c0dd1235330))
* resolve sync helper review debt ([610531f](https://github.com/stranske/Workflows/commit/610531f9d9f2892d22ae5b67df31d05ab3435e98))
* resolve sync helper review debt ([b683275](https://github.com/stranske/Workflows/commit/b683275a9a32a1b8253fc620f9ed3c7584532322))
* resolve sync review followup markers ([c2065bd](https://github.com/stranske/Workflows/commit/c2065bdf597d9e9c08e3cb59a15cd88db4686443))
* resolve sync tracker review debt ([e863c86](https://github.com/stranske/Workflows/commit/e863c860e6d4fffdf2863adf489ae914ad6e3306))
* resolve sync tracker review debt ([bb4d1b9](https://github.com/stranske/Workflows/commit/bb4d1b95248c758f62874494bc115639ed1c7ea8))
* resolve synced API client review debt ([#2250](https://github.com/stranske/Workflows/issues/2250)) ([47cc9bb](https://github.com/stranske/Workflows/commit/47cc9bbc8365faa6f0c7869fd64c1e69a6eda20d))
* resolve synced review debt ([#2248](https://github.com/stranske/Workflows/issues/2248)) ([28ef54c](https://github.com/stranske/Workflows/commit/28ef54ccfac96ef4899536d18eb5b76f6563b29f))
* resolve synced script type hygiene ([551f804](https://github.com/stranske/Workflows/commit/551f804fa083ed5003866b4a391ded2379d05835))
* resolve synced typecheck and gate summary failures ([c989974](https://github.com/stranske/Workflows/commit/c989974d7f676d3acbb6ccaf0e667afa6aca0184))
* resolve WORKFLOWS_STEWARD from env or module location in round2_runner ([#2331](https://github.com/stranske/Workflows/issues/2331)) ([6f80da4](https://github.com/stranske/Workflows/commit/6f80da4f87b9ff818b8fbaa86cce36dbba243058))
* retain langsmith fleet rollup artifact ([#2424](https://github.com/stranske/Workflows/issues/2424)) ([4744865](https://github.com/stranske/Workflows/commit/4744865dd6e59bcbaf6e43dd8e4ae8e9b1c136ce))
* route lock-held instructions to skip in keepalive worker gate ([#2330](https://github.com/stranske/Workflows/issues/2330)) ([af245c2](https://github.com/stranske/Workflows/commit/af245c261bf995439400564d4fccb0c4e97c9f3f))
* sanitize auto-pilot LangSmith env exports ([#2125](https://github.com/stranske/Workflows/issues/2125)) ([93a6c29](https://github.com/stranske/Workflows/commit/93a6c29c9fec486356cf5dd0a01db40177708efd))
* satisfy reusable ci scope mypy ([66e29b2](https://github.com/stranske/Workflows/commit/66e29b2a304168c228987840175c7df26ad0c45f))
* satisfy reusable ci scope mypy ([06166d9](https://github.com/stranske/Workflows/commit/06166d9c0dd483d037c66304a4c5c7abbfb97776))
* satisfy sync criterion ruff lint ([72e3bb4](https://github.com/stranske/Workflows/commit/72e3bb479439dbdbe8cd015608f74b24e07aad9e))
* satisfy sync criterion ruff lint ([ec518ad](https://github.com/stranske/Workflows/commit/ec518adbf5e29242eb50617bbd7c96fb83a1b30c))
* **security:** harden dependency bot actor checks ([#2429](https://github.com/stranske/Workflows/issues/2429)) ([5025c34](https://github.com/stranske/Workflows/commit/5025c34e7da551f266a462c6b644822d98c046e4))
* **selftest:** treat skipped zero-scenario runs as a clean pass ([#2307](https://github.com/stranske/Workflows/issues/2307)) ([a2c839a](https://github.com/stranske/Workflows/commit/a2c839aa3e3541272cb988485fe6a7c3c70d853b))
* simplify embedding provider model support ([#2252](https://github.com/stranske/Workflows/issues/2252)) ([476290c](https://github.com/stranske/Workflows/commit/476290c36aed3e2138298ba6fcb571368eeeac08))
* size round-2 subprocess timeout to full multi-turn budget ([#2334](https://github.com/stranske/Workflows/issues/2334)) ([8eb8a86](https://github.com/stranske/Workflows/commit/8eb8a86f78937299d69cc95504a1973c6f57d58f)), closes [#2326](https://github.com/stranske/Workflows/issues/2326)
* skip trip-planner vendored node modules sync ([#1969](https://github.com/stranske/Workflows/issues/1969)) ([809ee94](https://github.com/stranske/Workflows/commit/809ee94a1e15f0f65008fd6b2c838c22cb75559a))
* spawn agent in new session and use killpg to terminate process group ([#2333](https://github.com/stranske/Workflows/issues/2333)) ([6e7d3ab](https://github.com/stranske/Workflows/commit/6e7d3ab4465a0bdad12a9e46e10d4f43321fa108))
* sync gate summary helper to consumers ([#2427](https://github.com/stranske/Workflows/issues/2427)) ([dc55958](https://github.com/stranske/Workflows/commit/dc55958f8d7dd9eae35af202193df0d24be23eb0))
* sync reference pack helper to consumers ([d157bc1](https://github.com/stranske/Workflows/commit/d157bc1d800b30bf9b0da3d2927da1176342ed70))
* sync reference pack helper to consumers ([d2051ad](https://github.com/stranske/Workflows/commit/d2051ad8b2f401a0d313668e25d9ab3435611d26))
* **sync:** keep Template create-only workflows current ([a4968aa](https://github.com/stranske/Workflows/commit/a4968aaf2fff456b333f4874cd94e3f8b796ffa1))
* **sync:** manage docs/SETUP_CHECKLIST.md via the consumer sync manifest ([#2168](https://github.com/stranske/Workflows/issues/2168)) ([6c539be](https://github.com/stranske/Workflows/commit/6c539bea3232ae494d4d23f623a46ee5331965ad))
* **sync:** retire legacy consumer orchestrator ([#2163](https://github.com/stranske/Workflows/issues/2163)) ([08607f6](https://github.com/stranske/Workflows/commit/08607f6553ee4b376326c59385f0164b9c6f20f1))
* **templates:** add error_classifier.js to sparse-checkout in 5 consumer workflows ([#2398](https://github.com/stranske/Workflows/issues/2398)) ([07e521b](https://github.com/stranske/Workflows/commit/07e521b5044e75c746fbee37c8fc354ff083ecaf))
* **template:** unblock consumer-repo bootstrap (default_workflow_permissions, ci.yml pull_request trigger, guard allowlist) ([#2157](https://github.com/stranske/Workflows/issues/2157)) ([fe0dbbb](https://github.com/stranske/Workflows/commit/fe0dbbbbb2378c1f1cf22640d24ede4531ee84f7))
* unblock app baseline kit typecheck ([#2215](https://github.com/stranske/Workflows/issues/2215)) ([b902b42](https://github.com/stranske/Workflows/commit/b902b42fb1c8f19fcd1312115f23807508bc90f5))
* unblock dev version sync freshness reporting ([#1974](https://github.com/stranske/Workflows/issues/1974)) ([f9dbb10](https://github.com/stranske/Workflows/commit/f9dbb105cb3a639f83224500489fb7eb93155a2c))
* unblock renovate workflow updates ([#2426](https://github.com/stranske/Workflows/issues/2426)) ([dc781a8](https://github.com/stranske/Workflows/commit/dc781a85f1c12baa089f264e7fb25ea06b690857))
* unblock sync template gate failures ([#2217](https://github.com/stranske/Workflows/issues/2217)) ([6c97b27](https://github.com/stranske/Workflows/commit/6c97b27fb653923bd430cdd0f35ffdc27d00d95f))
* use canonical setup checklist maintenance link ([#2216](https://github.com/stranske/Workflows/issues/2216)) ([e2f4fde](https://github.com/stranske/Workflows/commit/e2f4fde21ac787772c8e9f4f8e551498bc543ade))
* use local eligibility action in workflows ([#2116](https://github.com/stranske/Workflows/issues/2116)) ([c5924e6](https://github.com/stranske/Workflows/commit/c5924e6ede6ca3e151e5d24dd09bd3986d9d0483))
* **verifier:** floor verdict at CONCERNS when CI failed on merge commit ([#2271](https://github.com/stranske/Workflows/issues/2271)) ([ec5fd58](https://github.com/stranske/Workflows/commit/ec5fd5862013c03c29f16e36d91bee45807f690a))
* **verifier:** include retry classifier in sparse checkouts ([c5ae1f5](https://github.com/stranske/Workflows/commit/c5ae1f5f7370504f74ee475b197117cb1824c739))
* **verifier:** pass checked PR number to reusable run ([e44246e](https://github.com/stranske/Workflows/commit/e44246ec1cdcfdccaf8c5e28ef7f42b87dce0ad4))
* **workflows:** error_classifier.js in root sparse-checkouts (+ green up the two pre-existing CI failures) ([#2402](https://github.com/stranske/Workflows/issues/2402)) ([494a262](https://github.com/stranske/Workflows/commit/494a2620485b7c18b3b77be62e329bb8504825d6))

## [1.3.0](https://github.com/stranske/Workflows/compare/v1.2.0...v1.3.0) (2026-06-17)


### Features

* **#2336:** add agent-stub garbage collector (prune_agent_stubs.py + maint-84) ([#2339](https://github.com/stranske/Workflows/issues/2339)) ([e43b361](https://github.com/stranske/Workflows/commit/e43b36147923303e27daca30d13ff2f8a0dbf8a4))
* add agent-event-eligibility composite action ([8c7c215](https://github.com/stranske/Workflows/commit/8c7c215cc2a88605684e357d7a53443dc07dcb3a))
* add artifact-cache composite action ([154d5a2](https://github.com/stranske/Workflows/commit/154d5a2e45a4d5428f4545d448a0d7a23a25e1fe))
* add deterministic docs-drift detector (scripts/check_docs_drift.py) ([#2416](https://github.com/stranske/Workflows/issues/2416)) ([c38cdd6](https://github.com/stranske/Workflows/commit/c38cdd6a0b27c60c9adf3d6ea3d2640084048d59))
* add issue-pr-context-assembly helper with token budget caps ([b0a0bc9](https://github.com/stranske/Workflows/commit/b0a0bc9eb5665d3013640157ccdd435eaf73e7bb))
* add path-classifier action ([#2000](https://github.com/stranske/Workflows/issues/2000)) ([c914b9a](https://github.com/stranske/Workflows/commit/c914b9ae05583862a9dcfad5982b4a754889852d))
* add release-please for automated releases ([#2408](https://github.com/stranske/Workflows/issues/2408)) ([4e380d1](https://github.com/stranske/Workflows/commit/4e380d18ed1825156ed6a308a5de3547f3ea47f2))
* add reusable-ci-scope helper for changed-input scenario selection ([6f8c388](https://github.com/stranske/Workflows/commit/6f8c388ef96a8275e101ac71d220dedcb10fe740))
* add Semgrep CE security scan (health-52-semgrep.yml) ([#2375](https://github.com/stranske/Workflows/issues/2375)) ([165f019](https://github.com/stranske/Workflows/commit/165f019bcc2bb4855dac00a7b39681ea3517f6c3))
* add shared runner library for prompt assembly + dispatch debounce ([#2024](https://github.com/stranske/Workflows/issues/2024)) ([cd18b3e](https://github.com/stranske/Workflows/commit/cd18b3e761d6483ec96a1d05a17b4712e5bb0ae3))
* add shared verifier config module ([#2038](https://github.com/stranske/Workflows/issues/2038)) ([7952540](https://github.com/stranske/Workflows/commit/7952540763fe342531e91b73eec1aea25eb28cde))
* add state-fingerprint shared helper for unchanged-state skip ([#1998](https://github.com/stranske/Workflows/issues/1998)) ([ac4b539](https://github.com/stranske/Workflows/commit/ac4b539c324c54ee8b53b0b57be389ee700413da))
* add sync-tracker-state shared library ([7e0c7ee](https://github.com/stranske/Workflows/commit/7e0c7eea16fe30b52124d75c86402616f747e242))
* add sync-tracker-state shared library ([89af857](https://github.com/stranske/Workflows/commit/89af8579f88c3ff7522780eb0ac85caf15d6f8d8))
* **agents:** add Cursor as a keepalive coding agent ([#2317](https://github.com/stranske/Workflows/issues/2317)) ([c505126](https://github.com/stranske/Workflows/commit/c50512601f8511951f2f8cb6549f8f33c94ec3b1))
* **agents:** wire agent:cursor into the autofix loop (Phase 1b) ([#2321](https://github.com/stranske/Workflows/issues/2321)) ([dbd9985](https://github.com/stranske/Workflows/commit/dbd998579752c0e06f4a429c418969c25430543e))
* **baseline-kit:** JSON/API response snapshot helper (api-snapshot modality) ([#2207](https://github.com/stranske/Workflows/issues/2207)) ([ea8ab51](https://github.com/stranske/Workflows/commit/ea8ab51fe05adb11087c29d0c669814ee50c39c9))
* **ci:** add maint-48 monthly docs-drift audit (seeds a scoped lane-actionable issue) ([#2367](https://github.com/stranske/Workflows/issues/2367)) ([d802198](https://github.com/stranske/Workflows/commit/d802198778bbfecf87904dbf1b4f079cf535959c))
* **ci:** add OpenSSF Scorecard report-only workflow ([#2376](https://github.com/stranske/Workflows/issues/2376)) ([#2377](https://github.com/stranske/Workflows/issues/2377)) ([d901069](https://github.com/stranske/Workflows/commit/d901069f322190b50a2b13540f539baadb267dc2))
* **ci:** add reusable cross-repo smoke workflow ([#2378](https://github.com/stranske/Workflows/issues/2378)) ([036af6c](https://github.com/stranske/Workflows/commit/036af6c05ac4d2f70e87bbd55c3cbaf2e8720220))
* extract auto-pilot transition logic ([#2051](https://github.com/stranske/Workflows/issues/2051)) ([a7bea98](https://github.com/stranske/Workflows/commit/a7bea98803b51d5354f6aac1111c71c5c0373ec7))
* **keepalive:** enforce pause/needs-human guardrails in the loop + level-based sweep ([#2267](https://github.com/stranske/Workflows/issues/2267)) ([#2283](https://github.com/stranske/Workflows/issues/2283)) ([b27df78](https://github.com/stranske/Workflows/commit/b27df78d2b5f28b833f1feefacd91a49d6d5ffeb))
* **maint:** automate fresh-consumer bootstrap GitHub-settings toggles ([#2170](https://github.com/stranske/Workflows/issues/2170)) ([#2171](https://github.com/stranske/Workflows/issues/2171)) ([31cd968](https://github.com/stranske/Workflows/commit/31cd968f3afaf9dc5d72de35afc59ce5b5fff36f))
* register stranske/learning-management-system as first-party consumer ([#2156](https://github.com/stranske/Workflows/issues/2156)) ([a0354c3](https://github.com/stranske/Workflows/commit/a0354c32b35a7c8650a0c5a68cd6775560a794d5))
* **repo-review:** cycle-bind blanket approvals (stale-feedback guard) ([#2272](https://github.com/stranske/Workflows/issues/2272) core) ([#2285](https://github.com/stranske/Workflows/issues/2285)) ([d2488e5](https://github.com/stranske/Workflows/commit/d2488e56fd4cb6838155c05453c6892d300f528b))
* **test:** add bot comment handler fixture coverage ([#2047](https://github.com/stranske/Workflows/issues/2047)) ([9bea92b](https://github.com/stranske/Workflows/commit/9bea92b2a0820719f459e751a448736a1e264704))
* **test:** add contract fixtures for reusable-10-ci-python inputs and artifacts ([#2055](https://github.com/stranske/Workflows/issues/2055)) ([63dc635](https://github.com/stranske/Workflows/commit/63dc635bdd6f9efdcfa44b7f790838004157119b))
* **test:** add fixture coverage for maint-50 tool-version parsing ([#2054](https://github.com/stranske/Workflows/issues/2054)) ([7364038](https://github.com/stranske/Workflows/commit/7364038c84ca597d9d0c8d068e926ba77bc651fd))
* **test:** add issue intake import fixtures ([#2053](https://github.com/stranske/Workflows/issues/2053)) ([6f96675](https://github.com/stranske/Workflows/commit/6f966752317b523305d36dbc3422353852cbef78))
* validate agent registry capacity blocks ([#2353](https://github.com/stranske/Workflows/issues/2353)) ([7d01d66](https://github.com/stranske/Workflows/commit/7d01d669128891cc3257da98e0098752b8a3dd80))
* wire agent-event-eligibility into 8 event-no-op-gate workflows ([#2003](https://github.com/stranske/Workflows/issues/2003)) ([6132c28](https://github.com/stranske/Workflows/commit/6132c28b6a9daef62e4a36f5abda716b1be67b48))
* wire artifact-cache into workflows ([#2042](https://github.com/stranske/Workflows/issues/2042)) ([ba538b0](https://github.com/stranske/Workflows/commit/ba538b0ef3c6f5a323c2fc8ff1ce633b1de25a71))
* wire issue-pr-context-assembly into 5 workflows ([#2026](https://github.com/stranske/Workflows/issues/2026)) ([fdb4c0f](https://github.com/stranske/Workflows/commit/fdb4c0f7ba1b54b7965212c3d27796a8bd640e99))
* wire path-classifier into 4 first-party CI gate workflows (Workflows-side) ([#2001](https://github.com/stranske/Workflows/issues/2001)) ([0e0674d](https://github.com/stranske/Workflows/commit/0e0674d28914e6aab3b434619a8a1d9eecdce149))
* wire reusable-ci-scope into 4 reusable-CI workflows ([#2043](https://github.com/stranske/Workflows/issues/2043)) ([c5c29ac](https://github.com/stranske/Workflows/commit/c5c29acf03a96b7f81ed5919b5d646d33f52e929))
* wire runner library into workflows ([#2027](https://github.com/stranske/Workflows/issues/2027)) ([f12a97b](https://github.com/stranske/Workflows/commit/f12a97b1bbbe684b20eb07c892100b63ce4e38b0))
* wire shared verifier config ([#2041](https://github.com/stranske/Workflows/issues/2041)) ([6bfb733](https://github.com/stranske/Workflows/commit/6bfb733d277a8132c5f1b2b98a77740c2906400e))
* wire state-fingerprint into 6 unchanged-state-skip workflows ([#2002](https://github.com/stranske/Workflows/issues/2002)) ([98f18b8](https://github.com/stranske/Workflows/commit/98f18b8cb57e94ee34ed9a00344a1e3d8a02abd2))
* wire sync-tracker-state library into sync workflows ([#2025](https://github.com/stranske/Workflows/issues/2025)) ([129cfc0](https://github.com/stranske/Workflows/commit/129cfc00ee80ee14ca0860e7fe1a573435653ebc))


### Bug Fixes

* add artifact cache consumer template ([f870067](https://github.com/stranske/Workflows/commit/f87006724d2e6f588038d315f4d3ea23bf00c16d))
* add artifact cache consumer template ([ada487e](https://github.com/stranske/Workflows/commit/ada487ed1410dc7a0fcb395186504cf08971880b))
* address Collab Admin sync review blockers ([8ac4b6f](https://github.com/stranske/Workflows/commit/8ac4b6f73d03ff7d98bd126c20e52e574c38a946))
* address consumer sync review feedback ([9c68799](https://github.com/stranske/Workflows/commit/9c687996e48384e41529dbffb25ac37d0d14f63c))
* address current sync review blockers ([d9a92a4](https://github.com/stranske/Workflows/commit/d9a92a4ff0545eff99b7bf7aada93c6cfbbfaea6))
* address current sync review blockers ([38d53d3](https://github.com/stranske/Workflows/commit/38d53d35018cab2c6352ce5910ec0d2514b45f55))
* address final sync review debt ([#2069](https://github.com/stranske/Workflows/issues/2069)) ([b944e1c](https://github.com/stranske/Workflows/commit/b944e1c6ae70e10fbc612d543957e524b09785fc))
* address refreshed sync review blockers ([#1945](https://github.com/stranske/Workflows/issues/1945)) ([f896bcb](https://github.com/stranske/Workflows/commit/f896bcbf71356eb95128062f53c1a8ccd7bae9d5))
* address replacement sync review blockers ([#2060](https://github.com/stranske/Workflows/issues/2060)) ([e09cfbb](https://github.com/stranske/Workflows/commit/e09cfbb411eabab32448e148ba491675d40e0f22))
* address replacement sync review debt ([3990dcb](https://github.com/stranske/Workflows/commit/3990dcbc47af3ddf1528d69373776744e8cf880c))
* address replacement sync review debt ([12c598a](https://github.com/stranske/Workflows/commit/12c598ad5be15b7e08da0eb44182978e8d0cf87a))
* address sync helper review debt ([50ad3bc](https://github.com/stranske/Workflows/commit/50ad3bca0d53b081e743f2603444ed2888d692e6))
* address sync helper review debt ([45e0058](https://github.com/stranske/Workflows/commit/45e00580ea8e59626e59dea71b0a41bb84959512))
* address sync review automation debt ([#2062](https://github.com/stranske/Workflows/issues/2062)) ([1339094](https://github.com/stranske/Workflows/commit/1339094087e2552adb4be8fc19391a65f6a6dc25))
* address sync review blockers ([#2058](https://github.com/stranske/Workflows/issues/2058)) ([2f3ae1d](https://github.com/stranske/Workflows/commit/2f3ae1dfdacf716ca9d39be9cc05160190765bf0))
* address sync review blockers ([#2059](https://github.com/stranske/Workflows/issues/2059)) ([8b12c11](https://github.com/stranske/Workflows/commit/8b12c11376e4c87f0f3def88c8b34c302d5c4b5a))
* address sync review feedback ([a3b2043](https://github.com/stranske/Workflows/commit/a3b2043b02fb08f2c1dc60f62ff168ea2509cf5e))
* address sync review feedback ([c8253fb](https://github.com/stranske/Workflows/commit/c8253fbc3e10f8a3a74e1b79dce7dd05b54caf80))
* address sync review feedback ([b975c90](https://github.com/stranske/Workflows/commit/b975c900bcb4fa40d9ab04ad6cf78485f7933469))
* address sync review follow-ups ([#2119](https://github.com/stranske/Workflows/issues/2119)) ([f3098b7](https://github.com/stranske/Workflows/commit/f3098b759f619007b4850f52956ef7525273f651))
* address sync review followups ([#2063](https://github.com/stranske/Workflows/issues/2063)) ([be246c1](https://github.com/stranske/Workflows/commit/be246c17ba7041107c4a0fc5c4cf6e6ccaf46505))
* address sync review helper feedback ([#2040](https://github.com/stranske/Workflows/issues/2040)) ([5f2cdce](https://github.com/stranske/Workflows/commit/5f2cdcefbc90142e95a564351f84900315915214))
* address sync review rerun blockers ([598469d](https://github.com/stranske/Workflows/commit/598469d200e8498c131c169d7d319abeaa2c4036))
* address sync review rerun blockers ([186176a](https://github.com/stranske/Workflows/commit/186176ae9398873d41e1bc1781aade98b93ccfbc))
* address sync review source blockers ([#1940](https://github.com/stranske/Workflows/issues/1940)) ([3546ba5](https://github.com/stranske/Workflows/commit/3546ba58036e097e10202e05d49ac20ca6d860d5))
* address sync review source context regressions ([#1957](https://github.com/stranske/Workflows/issues/1957)) ([aae9aaf](https://github.com/stranske/Workflows/commit/aae9aaf0f5abb9041cdf29cd628d89bc53addd73))
* address sync source review blockers ([#1941](https://github.com/stranske/Workflows/issues/1941)) ([e8b35a3](https://github.com/stranske/Workflows/commit/e8b35a3c9216220c2f00dd01de6803798c9785f8))
* align autofix tool pin ownership ([#1971](https://github.com/stranske/Workflows/issues/1971)) ([f185e71](https://github.com/stranske/Workflows/commit/f185e71e4672169088c37a5a16132587045a21ba))
* align weekly metrics review contracts ([31af196](https://github.com/stranske/Workflows/commit/31af196c0530471372ed3ce6c5740caba0bf40fb))
* allow post ci summary path execution ([a03c6ff](https://github.com/stranske/Workflows/commit/a03c6ff48a237a1725df2f34ed0a44d978e70e41))
* allow post ci summary path execution ([5e0c177](https://github.com/stranske/Workflows/commit/5e0c177293ff5e0e67f28a8a96e34b512bd2952f))
* **app-baseline-kit:** ship PEP 561 py.typed marker ([#2204](https://github.com/stranske/Workflows/issues/2204)) ([13f9488](https://github.com/stranske/Workflows/commit/13f94883220bbfb0ca69a4666fb44a49e0ae8172))
* **autofix:** remove invalid workflow_job trigger from consumer template ([#2111](https://github.com/stranske/Workflows/issues/2111)) ([9c0b8fe](https://github.com/stranske/Workflows/commit/9c0b8fe56a3ae867ab8b704675ed1c6f4e683a56))
* avoid packaged test submodule masking ([29b5a38](https://github.com/stranske/Workflows/commit/29b5a38c8206e6de9b2f054744252ef885ad61c2))
* **backplane:** conformance gate skips on missing run envelope ([a16f3c4](https://github.com/stranske/Workflows/commit/a16f3c41e0ce8d22a42711c0dbf7a757599411db))
* bound coverage guard artifact discovery ([#2166](https://github.com/stranske/Workflows/issues/2166)) ([f264f8f](https://github.com/stranske/Workflows/commit/f264f8f4d2e56d46597f6eb9d404ff8153108476))
* bump claude code review action ([#2084](https://github.com/stranske/Workflows/issues/2084)) ([3365ea9](https://github.com/stranske/Workflows/commit/3365ea99cf254fdbe7ec244041a32209cbf42dd9))
* bump claude code review action ([#2147](https://github.com/stranske/Workflows/issues/2147)) ([8748c0b](https://github.com/stranske/Workflows/commit/8748c0b2c7e5854627469cc9073bae160c596fc7))
* bump Codex CLI for gpt-5.5 runs ([e84cd3d](https://github.com/stranske/Workflows/commit/e84cd3dbfc1af85333e6956c4b1f8186f0b7dafa))
* bump shared consumer workflow actions ([#2146](https://github.com/stranske/Workflows/issues/2146)) ([42b3291](https://github.com/stranske/Workflows/commit/42b3291c7a2f2d4b42c7e86116f319ca7d758170))
* bump shared llm dependency pins ([#2149](https://github.com/stranske/Workflows/issues/2149)) ([a450c06](https://github.com/stranske/Workflows/commit/a450c067ee36f630e3c12f45f932ea1cabea9cfc))
* bump synced Claude Code action pin ([#1970](https://github.com/stranske/Workflows/issues/1970)) ([05403e0](https://github.com/stranske/Workflows/commit/05403e0d20069547296171cad4951f8a9b815c1c))
* bump workflow llm anthropic pin ([#2061](https://github.com/stranske/Workflows/issues/2061)) ([7305a59](https://github.com/stranske/Workflows/commit/7305a59b70c54dc97b06bf328e5dd5a6a807e318))
* carry forward sync review followups ([#2117](https://github.com/stranske/Workflows/issues/2117)) ([aa5fca7](https://github.com/stranske/Workflows/commit/aa5fca74c8cf97d74d6847359c580925402f1080))
* centralize checklist placeholder handling ([75c8462](https://github.com/stranske/Workflows/commit/75c8462e543d885f5a398a6d2e47d0767dd61018))
* clarify embedding provider import errors ([4f80749](https://github.com/stranske/Workflows/commit/4f80749627cee044886040427f6f0b1a6a1dbd8a))
* clear stale human blockers on keepalive success ([b01968e](https://github.com/stranske/Workflows/commit/b01968e878c83c83c949e894de5c64c0b4bfb48b))
* close remaining sync review debt ([#2065](https://github.com/stranske/Workflows/issues/2065)) ([bbb552d](https://github.com/stranske/Workflows/commit/bbb552da057ae61d4473d43c4e9305cbed1aabf2))
* collect priority weekly artifacts from producers ([#1946](https://github.com/stranske/Workflows/issues/1946)) ([559c763](https://github.com/stranske/Workflows/commit/559c76326138b8e3fc9720d212747bbe2556ea3f))
* complete metrics NDJSON parser consolidation ([7d1021d](https://github.com/stranske/Workflows/commit/7d1021db9485662bc1bec8db77a43a4229f7773a))
* consolidate 4 local _read_ndjson copies to canonical ndjson_parser ([#2340](https://github.com/stranske/Workflows/issues/2340)) ([c850cbf](https://github.com/stranske/Workflows/commit/c850cbf57ac1f2fa6808cc2ba54c0fa3823523d8))
* count LangSmith trace URL coverage ([#2124](https://github.com/stranske/Workflows/issues/2124)) ([a616da4](https://github.com/stranske/Workflows/commit/a616da4b1f32ae745f1fc2e12da7c7f4cabf5960))
* **cursor:** default cursor-agent to --model auto (stop gpt-5.5 Max API burn) ([#2381](https://github.com/stranske/Workflows/issues/2381)) ([4afc44f](https://github.com/stranske/Workflows/commit/4afc44f33f046597179d66097473897bc05d732f))
* **deps:** regenerate stale requirements.lock + reconcile pytest pin ([#2404](https://github.com/stranske/Workflows/issues/2404)) ([4e5f6fa](https://github.com/stranske/Workflows/commit/4e5f6fa38b5a6dc56656b5b1079d97229b549ad8))
* detect workflow sync feedback context ([#2032](https://github.com/stranske/Workflows/issues/2032)) ([8226332](https://github.com/stranske/Workflows/commit/8226332fd9e28145d7c2440ec3a464357a3901f4))
* dispose draft keepalive PRs ([42dcbe8](https://github.com/stranske/Workflows/commit/42dcbe8341656e395a224af981a22d19feb5f50f))
* dispose draft keepalive PRs ([7b0d88b](https://github.com/stranske/Workflows/commit/7b0d88bf8097cf85faf58f62ce3fc123a6f945b3))
* **docs:** register agents-keepalive-sweep.yml in workflow inventories + EXPECTED_NAMES ([#2286](https://github.com/stranske/Workflows/issues/2286)) ([c22c889](https://github.com/stranske/Workflows/commit/c22c889a637275fb101de7bceee332b0e2490100))
* drop placeholder checklist rows ([f6cea45](https://github.com/stranske/Workflows/commit/f6cea4550208687bf62561c35d186840f09b7e82))
* enforce Health 74 template drift guard ([#2358](https://github.com/stranske/Workflows/issues/2358)) ([88d7850](https://github.com/stranske/Workflows/commit/88d785032302e8cc663cd096f5bea47a85f403b7)), closes [#2344](https://github.com/stranske/Workflows/issues/2344)
* fall back to assembled claude prompt path ([#2067](https://github.com/stranske/Workflows/issues/2067)) ([84e7196](https://github.com/stranske/Workflows/commit/84e71963921e3e703f7e07fb90e991f7a3a6b205))
* finaliseSkip writes skip-count marker comment (issue [#2325](https://github.com/stranske/Workflows/issues/2325)) ([#2332](https://github.com/stranske/Workflows/issues/2332)) ([b5a326b](https://github.com/stranske/Workflows/commit/b5a326b0516f3c3b6b3773406208f2c5698143d9))
* group runtime dependency bumps ([7c07a3a](https://github.com/stranske/Workflows/commit/7c07a3ada881a542e10d94247013975f4889a854))
* group workflow llm dependency pins ([#2083](https://github.com/stranske/Workflows/issues/2083)) ([c6f2c49](https://github.com/stranske/Workflows/commit/c6f2c49d13a000bc69b9f7015ce80566cddc083b))
* **guard:** allow Wave 0 deprecated-workflow removals through Health 45 guard ([#2007](https://github.com/stranske/Workflows/issues/2007)) ([9a87e88](https://github.com/stranske/Workflows/commit/9a87e88315550c8f246817bb77e665f6d6c9d267))
* harden issue PR context marker decoding ([fd74ac9](https://github.com/stranske/Workflows/commit/fd74ac90fc51c23d4df0b7666622c6ac2688dbcb))
* harden pytest config discovery ([#2227](https://github.com/stranske/Workflows/issues/2227)) ([2a89714](https://github.com/stranske/Workflows/commit/2a89714b84903864def14a373de040147089c63d))
* harden pytest config pythonpath detection ([#2231](https://github.com/stranske/Workflows/issues/2231)) ([60ddb56](https://github.com/stranske/Workflows/commit/60ddb5615a7f1eabce1c5a52e3d0ee6df96ce1c3))
* harden sync review context storage ([3ec58b7](https://github.com/stranske/Workflows/commit/3ec58b79c2d54b0c3c13b9ba64ddc05fb541af17))
* harden sync review source fixes ([3156439](https://github.com/stranske/Workflows/commit/3156439a64571bde3e8a9ba655fb2b00b92a0849))
* harden synced dependency tooling ([08efd8a](https://github.com/stranske/Workflows/commit/08efd8ad97f9040a2db12c9167fda66648e30693))
* harden synced metrics parser ([5646eec](https://github.com/stranske/Workflows/commit/5646eec72d8a26c1bb053d602c977153c74cfadc))
* harden synced metrics parser ([4590511](https://github.com/stranske/Workflows/commit/459051114fd11b1a930ea04d0344e69dbad7f359))
* harden synced runner helpers ([#2044](https://github.com/stranske/Workflows/issues/2044)) ([2e359bb](https://github.com/stranske/Workflows/commit/2e359bbf806cd2871d608dc10475e3b2d2d81dcb))
* harden tracker matching and eligibility checkout ([#2121](https://github.com/stranske/Workflows/issues/2121)) ([40d5594](https://github.com/stranske/Workflows/commit/40d5594478a15aaa02c86d80d17ab5a243b0a7c6))
* **health-74:** re-baseline 7 stale template-drift allowlist entries ([#2397](https://github.com/stranske/Workflows/issues/2397)) ([f6378d5](https://github.com/stranske/Workflows/commit/f6378d53a36192ee1a17c9588be7c67a5b5df18c))
* ignore test helper modules in dependency sync ([#2221](https://github.com/stranske/Workflows/issues/2221)) ([221a83f](https://github.com/stranske/Workflows/commit/221a83f7799169d25da52aff4e26b1c82b103bd4))
* include manifest path in contract load errors ([#2218](https://github.com/stranske/Workflows/issues/2218)) ([0833781](https://github.com/stranske/Workflows/commit/083378150435ce77df939ce9d3a5274029084ccf))
* infer agent from branch before falling back to default ([91fda11](https://github.com/stranske/Workflows/commit/91fda1154140ed40fc5d195fe4c1e406e5263e72))
* **issue-pr-context:** floor token estimate at chars/4 to honor budget on compressible inputs ([#2035](https://github.com/stranske/Workflows/issues/2035)) ([14712a7](https://github.com/stranske/Workflows/commit/14712a74486e8cc0325e7a818896dd75b32865ec))
* keep autofix pins out of template sync ([4a242d0](https://github.com/stranske/Workflows/commit/4a242d0dee51ed00e3a271e3441af475ffbb0597))
* keep OpenAI embedding api key runtime-compatible ([d6671de](https://github.com/stranske/Workflows/commit/d6671de8acc0e2116ff750242503d71abeed5e5f))
* keep OpenAI embedding api key runtime-compatible ([ed2b6d1](https://github.com/stranske/Workflows/commit/ed2b6d12b00eb2ba419ca562744195e03132f44b))
* keep OpenAI embedding key typed ([dac84c9](https://github.com/stranske/Workflows/commit/dac84c9ea5fb5a3269de9ce10caa134d16f57886))
* keep packaged test helper detection ([f375fd1](https://github.com/stranske/Workflows/commit/f375fd1c92f6cb0569f4c793dd1885eb49e698f2))
* keep synced metrics script self-contained ([6456318](https://github.com/stranske/Workflows/commit/6456318693452d93e6e4be49edb4f82ba62e883a))
* keep synced metrics script self-contained ([ca668dd](https://github.com/stranske/Workflows/commit/ca668dd1d60b54742ef3a94edfa96b7ef857e648))
* keepalive no-checklist handling + state-fingerprint 401/403 fallback ([#2010](https://github.com/stranske/Workflows/issues/2010)) ([3e95db2](https://github.com/stranske/Workflows/commit/3e95db222c008dacb5eedb7f74d5c6c288bf494b))
* **keepalive:** bound completed run-cap lookback ([#2322](https://github.com/stranske/Workflows/issues/2322)) ([0af9af7](https://github.com/stranske/Workflows/commit/0af9af7babd27ce1c5e3664149f610b83f9e12f6))
* **keepalive:** honor dry-run for post-work mutations ([#2269](https://github.com/stranske/Workflows/issues/2269)) ([#2293](https://github.com/stranske/Workflows/issues/2293)) ([d82b31b](https://github.com/stranske/Workflows/commit/d82b31b2a72d33635fda5c9f456f2decd8c78dff))
* **keepalive:** normaliseConfig preserves verifier_agent / progress_review_threshold / complete_gate_failure_rounds ([#2329](https://github.com/stranske/Workflows/issues/2329)) ([72e7551](https://github.com/stranske/Workflows/commit/72e75514601b68e2e8c7105c987d31da8bc5db4c))
* **langsmith:** stop zero-signal dashboard churn ([#2273](https://github.com/stranske/Workflows/issues/2273)) ([f5fcb08](https://github.com/stranske/Workflows/commit/f5fcb088dbca9cadd5ac0292e8b1dcfc0fc10ee0))
* **maint-65:** add idempotent label docs sync tests ([#1992](https://github.com/stranske/Workflows/issues/1992)) ([d5fd721](https://github.com/stranske/Workflows/commit/d5fd721f4039f5c4222cf03167d6db358560a3cc))
* **maint-69:** open ops issue on sync failure ([#1977](https://github.com/stranske/Workflows/issues/1977)) ([256b29c](https://github.com/stranske/Workflows/commit/256b29ca07a2b8fd6f566f55097eabb674457f5b))
* **maint:** use published action versions in bootstrap workflow ([edf3125](https://github.com/stranske/Workflows/commit/edf3125455a1241f22f19042d43f2944144920f1))
* narrow workflow sync acceptance markers ([68841e0](https://github.com/stranske/Workflows/commit/68841e01bead5fe8d60e9fb4270b8865cb9def5f))
* narrow workflow sync acceptance markers ([01a009b](https://github.com/stranske/Workflows/commit/01a009b5d156fa17216d00d616909020fe69299e))
* pass OpenAI embeddings api key as SecretStr ([7761664](https://github.com/stranske/Workflows/commit/77616646727b5ff8a96e3ce74a8f19ecaff71502))
* pass OpenAI embeddings api key as SecretStr ([aa6f19a](https://github.com/stranske/Workflows/commit/aa6f19a0022e396aa2131cc4a78d77dcbfe320f6))
* pass OpenAI embeddings api key as string ([#2255](https://github.com/stranske/Workflows/issues/2255)) ([ee3ef5a](https://github.com/stranske/Workflows/commit/ee3ef5a07526baae974431e9fd40ad4a32895ed9))
* pass OpenAI embeddings api key correctly ([#2253](https://github.com/stranske/Workflows/issues/2253)) ([220e4d5](https://github.com/stranske/Workflows/commit/220e4d503270402f9ab647f40359b9ea770308d9))
* pass PR number to fingerprint persistence ([8daf535](https://github.com/stranske/Workflows/commit/8daf535b83dba502dfd0a290417f4856456bb536))
* pin reusable ci workflows checkout ref ([#2068](https://github.com/stranske/Workflows/issues/2068)) ([1495e2d](https://github.com/stranske/Workflows/commit/1495e2d71e292708d5b41da7cb6cec4f8f806ebd))
* prefer gpt-5.5 for chatgpt codex runs ([#2239](https://github.com/stranske/Workflows/issues/2239)) ([b88c06d](https://github.com/stranske/Workflows/commit/b88c06d19ecf49c441a01560aae61fe10a679b50))
* preserve label-only tracker matching ([#2120](https://github.com/stranske/Workflows/issues/2120)) ([f5e74e0](https://github.com/stranske/Workflows/commit/f5e74e0f1cdf95e8d237d12cdc63bbf53f1f6439))
* preserve metrics after partial parse errors ([44d51b7](https://github.com/stranske/Workflows/commit/44d51b72f58af2242821fae89108ea2c8d4d2d2c))
* preserve metrics after partial parse errors ([088fd4f](https://github.com/stranske/Workflows/commit/088fd4f8bd40479ac83452833a7442a4e4f30eb8))
* read pytest pythonpath configs ([#2226](https://github.com/stranske/Workflows/issues/2226)) ([1889240](https://github.com/stranske/Workflows/commit/18892408ec48b75a020f49435add3abec4be57c0))
* refine packaged test module detection ([#2225](https://github.com/stranske/Workflows/issues/2225)) ([d0a03fc](https://github.com/stranske/Workflows/commit/d0a03fccf2d7417ee2f6dd1179b0ad9cf42a39c1))
* refine test helper dependency detection ([#2222](https://github.com/stranske/Workflows/issues/2222)) ([edca117](https://github.com/stranske/Workflows/commit/edca1176fcce7cbb661e8b639c6f891863d460af))
* require coverage artifacts for coverage guard run ([#2164](https://github.com/stranske/Workflows/issues/2164)) ([c3f0074](https://github.com/stranske/Workflows/commit/c3f00747347439f9bc6f023734df6f8b7aa682c9))
* require tracker identity markers ([#2050](https://github.com/stranske/Workflows/issues/2050)) ([b68d433](https://github.com/stranske/Workflows/commit/b68d433a1f21a6bf420d98ccfad0c650606febb8))
* resolve pythonpath review debt ([#2232](https://github.com/stranske/Workflows/issues/2232)) ([b5491d8](https://github.com/stranske/Workflows/commit/b5491d83a1ef746a37e085ac8a6a80dc2ad62949))
* resolve remaining sync review debt ([6d24b9a](https://github.com/stranske/Workflows/commit/6d24b9a0fd855df3bcec9c55b9fbcd5e26fce02f))
* resolve reusable CI helper checkouts to the pinned ref ([#2346](https://github.com/stranske/Workflows/issues/2346)) ([901210f](https://github.com/stranske/Workflows/commit/901210fe0b09dec38d43c0756cc34c0dd1235330))
* resolve sync helper review debt ([610531f](https://github.com/stranske/Workflows/commit/610531f9d9f2892d22ae5b67df31d05ab3435e98))
* resolve sync helper review debt ([b683275](https://github.com/stranske/Workflows/commit/b683275a9a32a1b8253fc620f9ed3c7584532322))
* resolve sync review followup markers ([c2065bd](https://github.com/stranske/Workflows/commit/c2065bdf597d9e9c08e3cb59a15cd88db4686443))
* resolve sync tracker review debt ([e863c86](https://github.com/stranske/Workflows/commit/e863c860e6d4fffdf2863adf489ae914ad6e3306))
* resolve sync tracker review debt ([bb4d1b9](https://github.com/stranske/Workflows/commit/bb4d1b95248c758f62874494bc115639ed1c7ea8))
* resolve synced API client review debt ([#2250](https://github.com/stranske/Workflows/issues/2250)) ([47cc9bb](https://github.com/stranske/Workflows/commit/47cc9bbc8365faa6f0c7869fd64c1e69a6eda20d))
* resolve synced review debt ([#2248](https://github.com/stranske/Workflows/issues/2248)) ([28ef54c](https://github.com/stranske/Workflows/commit/28ef54ccfac96ef4899536d18eb5b76f6563b29f))
* resolve synced script type hygiene ([551f804](https://github.com/stranske/Workflows/commit/551f804fa083ed5003866b4a391ded2379d05835))
* resolve synced typecheck and gate summary failures ([c989974](https://github.com/stranske/Workflows/commit/c989974d7f676d3acbb6ccaf0e667afa6aca0184))
* resolve WORKFLOWS_STEWARD from env or module location in round2_runner ([#2331](https://github.com/stranske/Workflows/issues/2331)) ([6f80da4](https://github.com/stranske/Workflows/commit/6f80da4f87b9ff818b8fbaa86cce36dbba243058))
* retain langsmith fleet rollup artifact ([#2424](https://github.com/stranske/Workflows/issues/2424)) ([4744865](https://github.com/stranske/Workflows/commit/4744865dd6e59bcbaf6e43dd8e4ae8e9b1c136ce))
* route lock-held instructions to skip in keepalive worker gate ([#2330](https://github.com/stranske/Workflows/issues/2330)) ([af245c2](https://github.com/stranske/Workflows/commit/af245c261bf995439400564d4fccb0c4e97c9f3f))
* sanitize auto-pilot LangSmith env exports ([#2125](https://github.com/stranske/Workflows/issues/2125)) ([93a6c29](https://github.com/stranske/Workflows/commit/93a6c29c9fec486356cf5dd0a01db40177708efd))
* satisfy reusable ci scope mypy ([66e29b2](https://github.com/stranske/Workflows/commit/66e29b2a304168c228987840175c7df26ad0c45f))
* satisfy reusable ci scope mypy ([06166d9](https://github.com/stranske/Workflows/commit/06166d9c0dd483d037c66304a4c5c7abbfb97776))
* satisfy sync criterion ruff lint ([72e3bb4](https://github.com/stranske/Workflows/commit/72e3bb479439dbdbe8cd015608f74b24e07aad9e))
* satisfy sync criterion ruff lint ([ec518ad](https://github.com/stranske/Workflows/commit/ec518adbf5e29242eb50617bbd7c96fb83a1b30c))
* **security:** harden dependency bot actor checks ([#2429](https://github.com/stranske/Workflows/issues/2429)) ([5025c34](https://github.com/stranske/Workflows/commit/5025c34e7da551f266a462c6b644822d98c046e4))
* **selftest:** treat skipped zero-scenario runs as a clean pass ([#2307](https://github.com/stranske/Workflows/issues/2307)) ([a2c839a](https://github.com/stranske/Workflows/commit/a2c839aa3e3541272cb988485fe6a7c3c70d853b))
* simplify embedding provider model support ([#2252](https://github.com/stranske/Workflows/issues/2252)) ([476290c](https://github.com/stranske/Workflows/commit/476290c36aed3e2138298ba6fcb571368eeeac08))
* size round-2 subprocess timeout to full multi-turn budget ([#2334](https://github.com/stranske/Workflows/issues/2334)) ([8eb8a86](https://github.com/stranske/Workflows/commit/8eb8a86f78937299d69cc95504a1973c6f57d58f)), closes [#2326](https://github.com/stranske/Workflows/issues/2326)
* skip trip-planner vendored node modules sync ([#1969](https://github.com/stranske/Workflows/issues/1969)) ([809ee94](https://github.com/stranske/Workflows/commit/809ee94a1e15f0f65008fd6b2c838c22cb75559a))
* spawn agent in new session and use killpg to terminate process group ([#2333](https://github.com/stranske/Workflows/issues/2333)) ([6e7d3ab](https://github.com/stranske/Workflows/commit/6e7d3ab4465a0bdad12a9e46e10d4f43321fa108))
* sync gate summary helper to consumers ([#2427](https://github.com/stranske/Workflows/issues/2427)) ([dc55958](https://github.com/stranske/Workflows/commit/dc55958f8d7dd9eae35af202193df0d24be23eb0))
* sync reference pack helper to consumers ([d157bc1](https://github.com/stranske/Workflows/commit/d157bc1d800b30bf9b0da3d2927da1176342ed70))
* sync reference pack helper to consumers ([d2051ad](https://github.com/stranske/Workflows/commit/d2051ad8b2f401a0d313668e25d9ab3435611d26))
* **sync:** keep Template create-only workflows current ([a4968aa](https://github.com/stranske/Workflows/commit/a4968aaf2fff456b333f4874cd94e3f8b796ffa1))
* **sync:** manage docs/SETUP_CHECKLIST.md via the consumer sync manifest ([#2168](https://github.com/stranske/Workflows/issues/2168)) ([6c539be](https://github.com/stranske/Workflows/commit/6c539bea3232ae494d4d23f623a46ee5331965ad))
* **sync:** retire legacy consumer orchestrator ([#2163](https://github.com/stranske/Workflows/issues/2163)) ([08607f6](https://github.com/stranske/Workflows/commit/08607f6553ee4b376326c59385f0164b9c6f20f1))
* **templates:** add error_classifier.js to sparse-checkout in 5 consumer workflows ([#2398](https://github.com/stranske/Workflows/issues/2398)) ([07e521b](https://github.com/stranske/Workflows/commit/07e521b5044e75c746fbee37c8fc354ff083ecaf))
* **template:** unblock consumer-repo bootstrap (default_workflow_permissions, ci.yml pull_request trigger, guard allowlist) ([#2157](https://github.com/stranske/Workflows/issues/2157)) ([fe0dbbb](https://github.com/stranske/Workflows/commit/fe0dbbbbb2378c1f1cf22640d24ede4531ee84f7))
* unblock app baseline kit typecheck ([#2215](https://github.com/stranske/Workflows/issues/2215)) ([b902b42](https://github.com/stranske/Workflows/commit/b902b42fb1c8f19fcd1312115f23807508bc90f5))
* unblock dev version sync freshness reporting ([#1974](https://github.com/stranske/Workflows/issues/1974)) ([f9dbb10](https://github.com/stranske/Workflows/commit/f9dbb105cb3a639f83224500489fb7eb93155a2c))
* unblock renovate workflow updates ([#2426](https://github.com/stranske/Workflows/issues/2426)) ([dc781a8](https://github.com/stranske/Workflows/commit/dc781a85f1c12baa089f264e7fb25ea06b690857))
* unblock sync template gate failures ([#2217](https://github.com/stranske/Workflows/issues/2217)) ([6c97b27](https://github.com/stranske/Workflows/commit/6c97b27fb653923bd430cdd0f35ffdc27d00d95f))
* use canonical setup checklist maintenance link ([#2216](https://github.com/stranske/Workflows/issues/2216)) ([e2f4fde](https://github.com/stranske/Workflows/commit/e2f4fde21ac787772c8e9f4f8e551498bc543ade))
* use local eligibility action in workflows ([#2116](https://github.com/stranske/Workflows/issues/2116)) ([c5924e6](https://github.com/stranske/Workflows/commit/c5924e6ede6ca3e151e5d24dd09bd3986d9d0483))
* **verifier:** floor verdict at CONCERNS when CI failed on merge commit ([#2271](https://github.com/stranske/Workflows/issues/2271)) ([ec5fd58](https://github.com/stranske/Workflows/commit/ec5fd5862013c03c29f16e36d91bee45807f690a))
* **verifier:** include retry classifier in sparse checkouts ([c5ae1f5](https://github.com/stranske/Workflows/commit/c5ae1f5f7370504f74ee475b197117cb1824c739))
* **verifier:** pass checked PR number to reusable run ([e44246e](https://github.com/stranske/Workflows/commit/e44246ec1cdcfdccaf8c5e28ef7f42b87dce0ad4))
* **workflows:** error_classifier.js in root sparse-checkouts (+ green up the two pre-existing CI failures) ([#2402](https://github.com/stranske/Workflows/issues/2402)) ([494a262](https://github.com/stranske/Workflows/commit/494a2620485b7c18b3b77be62e329bb8504825d6))

## [1.2.0](https://github.com/stranske/Workflows/compare/v1.1.2...v1.2.0) (2026-06-17)


### Features

* **#2336:** add agent-stub garbage collector (prune_agent_stubs.py + maint-84) ([#2339](https://github.com/stranske/Workflows/issues/2339)) ([e43b361](https://github.com/stranske/Workflows/commit/e43b36147923303e27daca30d13ff2f8a0dbf8a4))
* add agent-event-eligibility composite action ([8c7c215](https://github.com/stranske/Workflows/commit/8c7c215cc2a88605684e357d7a53443dc07dcb3a))
* add artifact-cache composite action ([154d5a2](https://github.com/stranske/Workflows/commit/154d5a2e45a4d5428f4545d448a0d7a23a25e1fe))
* add deterministic docs-drift detector (scripts/check_docs_drift.py) ([#2416](https://github.com/stranske/Workflows/issues/2416)) ([c38cdd6](https://github.com/stranske/Workflows/commit/c38cdd6a0b27c60c9adf3d6ea3d2640084048d59))
* add issue-pr-context-assembly helper with token budget caps ([b0a0bc9](https://github.com/stranske/Workflows/commit/b0a0bc9eb5665d3013640157ccdd435eaf73e7bb))
* add path-classifier action ([#2000](https://github.com/stranske/Workflows/issues/2000)) ([c914b9a](https://github.com/stranske/Workflows/commit/c914b9ae05583862a9dcfad5982b4a754889852d))
* add release-please for automated releases ([#2408](https://github.com/stranske/Workflows/issues/2408)) ([4e380d1](https://github.com/stranske/Workflows/commit/4e380d18ed1825156ed6a308a5de3547f3ea47f2))
* add reusable-ci-scope helper for changed-input scenario selection ([6f8c388](https://github.com/stranske/Workflows/commit/6f8c388ef96a8275e101ac71d220dedcb10fe740))
* add Semgrep CE security scan (health-52-semgrep.yml) ([#2375](https://github.com/stranske/Workflows/issues/2375)) ([165f019](https://github.com/stranske/Workflows/commit/165f019bcc2bb4855dac00a7b39681ea3517f6c3))
* add shared runner library for prompt assembly + dispatch debounce ([#2024](https://github.com/stranske/Workflows/issues/2024)) ([cd18b3e](https://github.com/stranske/Workflows/commit/cd18b3e761d6483ec96a1d05a17b4712e5bb0ae3))
* add shared verifier config module ([#2038](https://github.com/stranske/Workflows/issues/2038)) ([7952540](https://github.com/stranske/Workflows/commit/7952540763fe342531e91b73eec1aea25eb28cde))
* add state-fingerprint shared helper for unchanged-state skip ([#1998](https://github.com/stranske/Workflows/issues/1998)) ([ac4b539](https://github.com/stranske/Workflows/commit/ac4b539c324c54ee8b53b0b57be389ee700413da))
* add sync-tracker-state shared library ([7e0c7ee](https://github.com/stranske/Workflows/commit/7e0c7eea16fe30b52124d75c86402616f747e242))
* add sync-tracker-state shared library ([89af857](https://github.com/stranske/Workflows/commit/89af8579f88c3ff7522780eb0ac85caf15d6f8d8))
* **agents:** add Cursor as a keepalive coding agent ([#2317](https://github.com/stranske/Workflows/issues/2317)) ([c505126](https://github.com/stranske/Workflows/commit/c50512601f8511951f2f8cb6549f8f33c94ec3b1))
* **agents:** wire agent:cursor into the autofix loop (Phase 1b) ([#2321](https://github.com/stranske/Workflows/issues/2321)) ([dbd9985](https://github.com/stranske/Workflows/commit/dbd998579752c0e06f4a429c418969c25430543e))
* **baseline-kit:** JSON/API response snapshot helper (api-snapshot modality) ([#2207](https://github.com/stranske/Workflows/issues/2207)) ([ea8ab51](https://github.com/stranske/Workflows/commit/ea8ab51fe05adb11087c29d0c669814ee50c39c9))
* **ci:** add maint-48 monthly docs-drift audit (seeds a scoped lane-actionable issue) ([#2367](https://github.com/stranske/Workflows/issues/2367)) ([d802198](https://github.com/stranske/Workflows/commit/d802198778bbfecf87904dbf1b4f079cf535959c))
* **ci:** add OpenSSF Scorecard report-only workflow ([#2376](https://github.com/stranske/Workflows/issues/2376)) ([#2377](https://github.com/stranske/Workflows/issues/2377)) ([d901069](https://github.com/stranske/Workflows/commit/d901069f322190b50a2b13540f539baadb267dc2))
* **ci:** add reusable cross-repo smoke workflow ([#2378](https://github.com/stranske/Workflows/issues/2378)) ([036af6c](https://github.com/stranske/Workflows/commit/036af6c05ac4d2f70e87bbd55c3cbaf2e8720220))
* extract auto-pilot transition logic ([#2051](https://github.com/stranske/Workflows/issues/2051)) ([a7bea98](https://github.com/stranske/Workflows/commit/a7bea98803b51d5354f6aac1111c71c5c0373ec7))
* **keepalive:** enforce pause/needs-human guardrails in the loop + level-based sweep ([#2267](https://github.com/stranske/Workflows/issues/2267)) ([#2283](https://github.com/stranske/Workflows/issues/2283)) ([b27df78](https://github.com/stranske/Workflows/commit/b27df78d2b5f28b833f1feefacd91a49d6d5ffeb))
* **maint:** automate fresh-consumer bootstrap GitHub-settings toggles ([#2170](https://github.com/stranske/Workflows/issues/2170)) ([#2171](https://github.com/stranske/Workflows/issues/2171)) ([31cd968](https://github.com/stranske/Workflows/commit/31cd968f3afaf9dc5d72de35afc59ce5b5fff36f))
* register stranske/learning-management-system as first-party consumer ([#2156](https://github.com/stranske/Workflows/issues/2156)) ([a0354c3](https://github.com/stranske/Workflows/commit/a0354c32b35a7c8650a0c5a68cd6775560a794d5))
* **repo-review:** cycle-bind blanket approvals (stale-feedback guard) ([#2272](https://github.com/stranske/Workflows/issues/2272) core) ([#2285](https://github.com/stranske/Workflows/issues/2285)) ([d2488e5](https://github.com/stranske/Workflows/commit/d2488e56fd4cb6838155c05453c6892d300f528b))
* **test:** add bot comment handler fixture coverage ([#2047](https://github.com/stranske/Workflows/issues/2047)) ([9bea92b](https://github.com/stranske/Workflows/commit/9bea92b2a0820719f459e751a448736a1e264704))
* **test:** add contract fixtures for reusable-10-ci-python inputs and artifacts ([#2055](https://github.com/stranske/Workflows/issues/2055)) ([63dc635](https://github.com/stranske/Workflows/commit/63dc635bdd6f9efdcfa44b7f790838004157119b))
* **test:** add fixture coverage for maint-50 tool-version parsing ([#2054](https://github.com/stranske/Workflows/issues/2054)) ([7364038](https://github.com/stranske/Workflows/commit/7364038c84ca597d9d0c8d068e926ba77bc651fd))
* **test:** add issue intake import fixtures ([#2053](https://github.com/stranske/Workflows/issues/2053)) ([6f96675](https://github.com/stranske/Workflows/commit/6f966752317b523305d36dbc3422353852cbef78))
* validate agent registry capacity blocks ([#2353](https://github.com/stranske/Workflows/issues/2353)) ([7d01d66](https://github.com/stranske/Workflows/commit/7d01d669128891cc3257da98e0098752b8a3dd80))
* wire agent-event-eligibility into 8 event-no-op-gate workflows ([#2003](https://github.com/stranske/Workflows/issues/2003)) ([6132c28](https://github.com/stranske/Workflows/commit/6132c28b6a9daef62e4a36f5abda716b1be67b48))
* wire artifact-cache into workflows ([#2042](https://github.com/stranske/Workflows/issues/2042)) ([ba538b0](https://github.com/stranske/Workflows/commit/ba538b0ef3c6f5a323c2fc8ff1ce633b1de25a71))
* wire issue-pr-context-assembly into 5 workflows ([#2026](https://github.com/stranske/Workflows/issues/2026)) ([fdb4c0f](https://github.com/stranske/Workflows/commit/fdb4c0f7ba1b54b7965212c3d27796a8bd640e99))
* wire path-classifier into 4 first-party CI gate workflows (Workflows-side) ([#2001](https://github.com/stranske/Workflows/issues/2001)) ([0e0674d](https://github.com/stranske/Workflows/commit/0e0674d28914e6aab3b434619a8a1d9eecdce149))
* wire reusable-ci-scope into 4 reusable-CI workflows ([#2043](https://github.com/stranske/Workflows/issues/2043)) ([c5c29ac](https://github.com/stranske/Workflows/commit/c5c29acf03a96b7f81ed5919b5d646d33f52e929))
* wire runner library into workflows ([#2027](https://github.com/stranske/Workflows/issues/2027)) ([f12a97b](https://github.com/stranske/Workflows/commit/f12a97b1bbbe684b20eb07c892100b63ce4e38b0))
* wire shared verifier config ([#2041](https://github.com/stranske/Workflows/issues/2041)) ([6bfb733](https://github.com/stranske/Workflows/commit/6bfb733d277a8132c5f1b2b98a77740c2906400e))
* wire state-fingerprint into 6 unchanged-state-skip workflows ([#2002](https://github.com/stranske/Workflows/issues/2002)) ([98f18b8](https://github.com/stranske/Workflows/commit/98f18b8cb57e94ee34ed9a00344a1e3d8a02abd2))
* wire sync-tracker-state library into sync workflows ([#2025](https://github.com/stranske/Workflows/issues/2025)) ([129cfc0](https://github.com/stranske/Workflows/commit/129cfc00ee80ee14ca0860e7fe1a573435653ebc))


### Bug Fixes

* add artifact cache consumer template ([f870067](https://github.com/stranske/Workflows/commit/f87006724d2e6f588038d315f4d3ea23bf00c16d))
* add artifact cache consumer template ([ada487e](https://github.com/stranske/Workflows/commit/ada487ed1410dc7a0fcb395186504cf08971880b))
* address Collab Admin sync review blockers ([8ac4b6f](https://github.com/stranske/Workflows/commit/8ac4b6f73d03ff7d98bd126c20e52e574c38a946))
* address consumer sync review feedback ([9c68799](https://github.com/stranske/Workflows/commit/9c687996e48384e41529dbffb25ac37d0d14f63c))
* address current sync review blockers ([d9a92a4](https://github.com/stranske/Workflows/commit/d9a92a4ff0545eff99b7bf7aada93c6cfbbfaea6))
* address current sync review blockers ([38d53d3](https://github.com/stranske/Workflows/commit/38d53d35018cab2c6352ce5910ec0d2514b45f55))
* address final sync review debt ([#2069](https://github.com/stranske/Workflows/issues/2069)) ([b944e1c](https://github.com/stranske/Workflows/commit/b944e1c6ae70e10fbc612d543957e524b09785fc))
* address refreshed sync review blockers ([#1945](https://github.com/stranske/Workflows/issues/1945)) ([f896bcb](https://github.com/stranske/Workflows/commit/f896bcbf71356eb95128062f53c1a8ccd7bae9d5))
* address replacement sync review blockers ([#2060](https://github.com/stranske/Workflows/issues/2060)) ([e09cfbb](https://github.com/stranske/Workflows/commit/e09cfbb411eabab32448e148ba491675d40e0f22))
* address replacement sync review debt ([3990dcb](https://github.com/stranske/Workflows/commit/3990dcbc47af3ddf1528d69373776744e8cf880c))
* address replacement sync review debt ([12c598a](https://github.com/stranske/Workflows/commit/12c598ad5be15b7e08da0eb44182978e8d0cf87a))
* address sync helper review debt ([50ad3bc](https://github.com/stranske/Workflows/commit/50ad3bca0d53b081e743f2603444ed2888d692e6))
* address sync helper review debt ([45e0058](https://github.com/stranske/Workflows/commit/45e00580ea8e59626e59dea71b0a41bb84959512))
* address sync review automation debt ([#2062](https://github.com/stranske/Workflows/issues/2062)) ([1339094](https://github.com/stranske/Workflows/commit/1339094087e2552adb4be8fc19391a65f6a6dc25))
* address sync review blockers ([#2058](https://github.com/stranske/Workflows/issues/2058)) ([2f3ae1d](https://github.com/stranske/Workflows/commit/2f3ae1dfdacf716ca9d39be9cc05160190765bf0))
* address sync review blockers ([#2059](https://github.com/stranske/Workflows/issues/2059)) ([8b12c11](https://github.com/stranske/Workflows/commit/8b12c11376e4c87f0f3def88c8b34c302d5c4b5a))
* address sync review feedback ([a3b2043](https://github.com/stranske/Workflows/commit/a3b2043b02fb08f2c1dc60f62ff168ea2509cf5e))
* address sync review feedback ([c8253fb](https://github.com/stranske/Workflows/commit/c8253fbc3e10f8a3a74e1b79dce7dd05b54caf80))
* address sync review feedback ([b975c90](https://github.com/stranske/Workflows/commit/b975c900bcb4fa40d9ab04ad6cf78485f7933469))
* address sync review follow-ups ([#2119](https://github.com/stranske/Workflows/issues/2119)) ([f3098b7](https://github.com/stranske/Workflows/commit/f3098b759f619007b4850f52956ef7525273f651))
* address sync review followups ([#2063](https://github.com/stranske/Workflows/issues/2063)) ([be246c1](https://github.com/stranske/Workflows/commit/be246c17ba7041107c4a0fc5c4cf6e6ccaf46505))
* address sync review helper feedback ([#2040](https://github.com/stranske/Workflows/issues/2040)) ([5f2cdce](https://github.com/stranske/Workflows/commit/5f2cdcefbc90142e95a564351f84900315915214))
* address sync review rerun blockers ([598469d](https://github.com/stranske/Workflows/commit/598469d200e8498c131c169d7d319abeaa2c4036))
* address sync review rerun blockers ([186176a](https://github.com/stranske/Workflows/commit/186176ae9398873d41e1bc1781aade98b93ccfbc))
* address sync review source blockers ([#1940](https://github.com/stranske/Workflows/issues/1940)) ([3546ba5](https://github.com/stranske/Workflows/commit/3546ba58036e097e10202e05d49ac20ca6d860d5))
* address sync review source context regressions ([#1957](https://github.com/stranske/Workflows/issues/1957)) ([aae9aaf](https://github.com/stranske/Workflows/commit/aae9aaf0f5abb9041cdf29cd628d89bc53addd73))
* address sync source review blockers ([#1941](https://github.com/stranske/Workflows/issues/1941)) ([e8b35a3](https://github.com/stranske/Workflows/commit/e8b35a3c9216220c2f00dd01de6803798c9785f8))
* align autofix tool pin ownership ([#1971](https://github.com/stranske/Workflows/issues/1971)) ([f185e71](https://github.com/stranske/Workflows/commit/f185e71e4672169088c37a5a16132587045a21ba))
* align weekly metrics review contracts ([31af196](https://github.com/stranske/Workflows/commit/31af196c0530471372ed3ce6c5740caba0bf40fb))
* **app-baseline-kit:** ship PEP 561 py.typed marker ([#2204](https://github.com/stranske/Workflows/issues/2204)) ([13f9488](https://github.com/stranske/Workflows/commit/13f94883220bbfb0ca69a4666fb44a49e0ae8172))
* **autofix:** remove invalid workflow_job trigger from consumer template ([#2111](https://github.com/stranske/Workflows/issues/2111)) ([9c0b8fe](https://github.com/stranske/Workflows/commit/9c0b8fe56a3ae867ab8b704675ed1c6f4e683a56))
* avoid packaged test submodule masking ([29b5a38](https://github.com/stranske/Workflows/commit/29b5a38c8206e6de9b2f054744252ef885ad61c2))
* **backplane:** conformance gate skips on missing run envelope ([a16f3c4](https://github.com/stranske/Workflows/commit/a16f3c41e0ce8d22a42711c0dbf7a757599411db))
* bound coverage guard artifact discovery ([#2166](https://github.com/stranske/Workflows/issues/2166)) ([f264f8f](https://github.com/stranske/Workflows/commit/f264f8f4d2e56d46597f6eb9d404ff8153108476))
* bump claude code review action ([#2084](https://github.com/stranske/Workflows/issues/2084)) ([3365ea9](https://github.com/stranske/Workflows/commit/3365ea99cf254fdbe7ec244041a32209cbf42dd9))
* bump claude code review action ([#2147](https://github.com/stranske/Workflows/issues/2147)) ([8748c0b](https://github.com/stranske/Workflows/commit/8748c0b2c7e5854627469cc9073bae160c596fc7))
* bump Codex CLI for gpt-5.5 runs ([e84cd3d](https://github.com/stranske/Workflows/commit/e84cd3dbfc1af85333e6956c4b1f8186f0b7dafa))
* bump shared consumer workflow actions ([#2146](https://github.com/stranske/Workflows/issues/2146)) ([42b3291](https://github.com/stranske/Workflows/commit/42b3291c7a2f2d4b42c7e86116f319ca7d758170))
* bump shared llm dependency pins ([#2149](https://github.com/stranske/Workflows/issues/2149)) ([a450c06](https://github.com/stranske/Workflows/commit/a450c067ee36f630e3c12f45f932ea1cabea9cfc))
* bump synced Claude Code action pin ([#1970](https://github.com/stranske/Workflows/issues/1970)) ([05403e0](https://github.com/stranske/Workflows/commit/05403e0d20069547296171cad4951f8a9b815c1c))
* bump workflow llm anthropic pin ([#2061](https://github.com/stranske/Workflows/issues/2061)) ([7305a59](https://github.com/stranske/Workflows/commit/7305a59b70c54dc97b06bf328e5dd5a6a807e318))
* carry forward sync review followups ([#2117](https://github.com/stranske/Workflows/issues/2117)) ([aa5fca7](https://github.com/stranske/Workflows/commit/aa5fca74c8cf97d74d6847359c580925402f1080))
* centralize checklist placeholder handling ([75c8462](https://github.com/stranske/Workflows/commit/75c8462e543d885f5a398a6d2e47d0767dd61018))
* clarify embedding provider import errors ([4f80749](https://github.com/stranske/Workflows/commit/4f80749627cee044886040427f6f0b1a6a1dbd8a))
* clear stale human blockers on keepalive success ([b01968e](https://github.com/stranske/Workflows/commit/b01968e878c83c83c949e894de5c64c0b4bfb48b))
* close remaining sync review debt ([#2065](https://github.com/stranske/Workflows/issues/2065)) ([bbb552d](https://github.com/stranske/Workflows/commit/bbb552da057ae61d4473d43c4e9305cbed1aabf2))
* collect priority weekly artifacts from producers ([#1946](https://github.com/stranske/Workflows/issues/1946)) ([559c763](https://github.com/stranske/Workflows/commit/559c76326138b8e3fc9720d212747bbe2556ea3f))
* complete metrics NDJSON parser consolidation ([7d1021d](https://github.com/stranske/Workflows/commit/7d1021db9485662bc1bec8db77a43a4229f7773a))
* consolidate 4 local _read_ndjson copies to canonical ndjson_parser ([#2340](https://github.com/stranske/Workflows/issues/2340)) ([c850cbf](https://github.com/stranske/Workflows/commit/c850cbf57ac1f2fa6808cc2ba54c0fa3823523d8))
* count LangSmith trace URL coverage ([#2124](https://github.com/stranske/Workflows/issues/2124)) ([a616da4](https://github.com/stranske/Workflows/commit/a616da4b1f32ae745f1fc2e12da7c7f4cabf5960))
* **cursor:** default cursor-agent to --model auto (stop gpt-5.5 Max API burn) ([#2381](https://github.com/stranske/Workflows/issues/2381)) ([4afc44f](https://github.com/stranske/Workflows/commit/4afc44f33f046597179d66097473897bc05d732f))
* **deps:** regenerate stale requirements.lock + reconcile pytest pin ([#2404](https://github.com/stranske/Workflows/issues/2404)) ([4e5f6fa](https://github.com/stranske/Workflows/commit/4e5f6fa38b5a6dc56656b5b1079d97229b549ad8))
* detect workflow sync feedback context ([#2032](https://github.com/stranske/Workflows/issues/2032)) ([8226332](https://github.com/stranske/Workflows/commit/8226332fd9e28145d7c2440ec3a464357a3901f4))
* dispose draft keepalive PRs ([42dcbe8](https://github.com/stranske/Workflows/commit/42dcbe8341656e395a224af981a22d19feb5f50f))
* dispose draft keepalive PRs ([7b0d88b](https://github.com/stranske/Workflows/commit/7b0d88bf8097cf85faf58f62ce3fc123a6f945b3))
* **docs:** register agents-keepalive-sweep.yml in workflow inventories + EXPECTED_NAMES ([#2286](https://github.com/stranske/Workflows/issues/2286)) ([c22c889](https://github.com/stranske/Workflows/commit/c22c889a637275fb101de7bceee332b0e2490100))
* drop placeholder checklist rows ([f6cea45](https://github.com/stranske/Workflows/commit/f6cea4550208687bf62561c35d186840f09b7e82))
* enforce Health 74 template drift guard ([#2358](https://github.com/stranske/Workflows/issues/2358)) ([88d7850](https://github.com/stranske/Workflows/commit/88d785032302e8cc663cd096f5bea47a85f403b7)), closes [#2344](https://github.com/stranske/Workflows/issues/2344)
* fall back to assembled claude prompt path ([#2067](https://github.com/stranske/Workflows/issues/2067)) ([84e7196](https://github.com/stranske/Workflows/commit/84e71963921e3e703f7e07fb90e991f7a3a6b205))
* finaliseSkip writes skip-count marker comment (issue [#2325](https://github.com/stranske/Workflows/issues/2325)) ([#2332](https://github.com/stranske/Workflows/issues/2332)) ([b5a326b](https://github.com/stranske/Workflows/commit/b5a326b0516f3c3b6b3773406208f2c5698143d9))
* group runtime dependency bumps ([7c07a3a](https://github.com/stranske/Workflows/commit/7c07a3ada881a542e10d94247013975f4889a854))
* group workflow llm dependency pins ([#2083](https://github.com/stranske/Workflows/issues/2083)) ([c6f2c49](https://github.com/stranske/Workflows/commit/c6f2c49d13a000bc69b9f7015ce80566cddc083b))
* **guard:** allow Wave 0 deprecated-workflow removals through Health 45 guard ([#2007](https://github.com/stranske/Workflows/issues/2007)) ([9a87e88](https://github.com/stranske/Workflows/commit/9a87e88315550c8f246817bb77e665f6d6c9d267))
* harden issue PR context marker decoding ([fd74ac9](https://github.com/stranske/Workflows/commit/fd74ac90fc51c23d4df0b7666622c6ac2688dbcb))
* harden pytest config discovery ([#2227](https://github.com/stranske/Workflows/issues/2227)) ([2a89714](https://github.com/stranske/Workflows/commit/2a89714b84903864def14a373de040147089c63d))
* harden pytest config pythonpath detection ([#2231](https://github.com/stranske/Workflows/issues/2231)) ([60ddb56](https://github.com/stranske/Workflows/commit/60ddb5615a7f1eabce1c5a52e3d0ee6df96ce1c3))
* harden sync review context storage ([3ec58b7](https://github.com/stranske/Workflows/commit/3ec58b79c2d54b0c3c13b9ba64ddc05fb541af17))
* harden sync review source fixes ([3156439](https://github.com/stranske/Workflows/commit/3156439a64571bde3e8a9ba655fb2b00b92a0849))
* harden synced dependency tooling ([08efd8a](https://github.com/stranske/Workflows/commit/08efd8ad97f9040a2db12c9167fda66648e30693))
* harden synced metrics parser ([5646eec](https://github.com/stranske/Workflows/commit/5646eec72d8a26c1bb053d602c977153c74cfadc))
* harden synced metrics parser ([4590511](https://github.com/stranske/Workflows/commit/459051114fd11b1a930ea04d0344e69dbad7f359))
* harden synced runner helpers ([#2044](https://github.com/stranske/Workflows/issues/2044)) ([2e359bb](https://github.com/stranske/Workflows/commit/2e359bbf806cd2871d608dc10475e3b2d2d81dcb))
* harden tracker matching and eligibility checkout ([#2121](https://github.com/stranske/Workflows/issues/2121)) ([40d5594](https://github.com/stranske/Workflows/commit/40d5594478a15aaa02c86d80d17ab5a243b0a7c6))
* **health-74:** re-baseline 7 stale template-drift allowlist entries ([#2397](https://github.com/stranske/Workflows/issues/2397)) ([f6378d5](https://github.com/stranske/Workflows/commit/f6378d53a36192ee1a17c9588be7c67a5b5df18c))
* ignore test helper modules in dependency sync ([#2221](https://github.com/stranske/Workflows/issues/2221)) ([221a83f](https://github.com/stranske/Workflows/commit/221a83f7799169d25da52aff4e26b1c82b103bd4))
* include manifest path in contract load errors ([#2218](https://github.com/stranske/Workflows/issues/2218)) ([0833781](https://github.com/stranske/Workflows/commit/083378150435ce77df939ce9d3a5274029084ccf))
* infer agent from branch before falling back to default ([91fda11](https://github.com/stranske/Workflows/commit/91fda1154140ed40fc5d195fe4c1e406e5263e72))
* **issue-pr-context:** floor token estimate at chars/4 to honor budget on compressible inputs ([#2035](https://github.com/stranske/Workflows/issues/2035)) ([14712a7](https://github.com/stranske/Workflows/commit/14712a74486e8cc0325e7a818896dd75b32865ec))
* keep autofix pins out of template sync ([4a242d0](https://github.com/stranske/Workflows/commit/4a242d0dee51ed00e3a271e3441af475ffbb0597))
* keep OpenAI embedding api key runtime-compatible ([d6671de](https://github.com/stranske/Workflows/commit/d6671de8acc0e2116ff750242503d71abeed5e5f))
* keep OpenAI embedding api key runtime-compatible ([ed2b6d1](https://github.com/stranske/Workflows/commit/ed2b6d12b00eb2ba419ca562744195e03132f44b))
* keep OpenAI embedding key typed ([dac84c9](https://github.com/stranske/Workflows/commit/dac84c9ea5fb5a3269de9ce10caa134d16f57886))
* keep packaged test helper detection ([f375fd1](https://github.com/stranske/Workflows/commit/f375fd1c92f6cb0569f4c793dd1885eb49e698f2))
* keep synced metrics script self-contained ([6456318](https://github.com/stranske/Workflows/commit/6456318693452d93e6e4be49edb4f82ba62e883a))
* keep synced metrics script self-contained ([ca668dd](https://github.com/stranske/Workflows/commit/ca668dd1d60b54742ef3a94edfa96b7ef857e648))
* keepalive no-checklist handling + state-fingerprint 401/403 fallback ([#2010](https://github.com/stranske/Workflows/issues/2010)) ([3e95db2](https://github.com/stranske/Workflows/commit/3e95db222c008dacb5eedb7f74d5c6c288bf494b))
* **keepalive:** bound completed run-cap lookback ([#2322](https://github.com/stranske/Workflows/issues/2322)) ([0af9af7](https://github.com/stranske/Workflows/commit/0af9af7babd27ce1c5e3664149f610b83f9e12f6))
* **keepalive:** honor dry-run for post-work mutations ([#2269](https://github.com/stranske/Workflows/issues/2269)) ([#2293](https://github.com/stranske/Workflows/issues/2293)) ([d82b31b](https://github.com/stranske/Workflows/commit/d82b31b2a72d33635fda5c9f456f2decd8c78dff))
* **keepalive:** normaliseConfig preserves verifier_agent / progress_review_threshold / complete_gate_failure_rounds ([#2329](https://github.com/stranske/Workflows/issues/2329)) ([72e7551](https://github.com/stranske/Workflows/commit/72e75514601b68e2e8c7105c987d31da8bc5db4c))
* **langsmith:** stop zero-signal dashboard churn ([#2273](https://github.com/stranske/Workflows/issues/2273)) ([f5fcb08](https://github.com/stranske/Workflows/commit/f5fcb088dbca9cadd5ac0292e8b1dcfc0fc10ee0))
* **maint-65:** add idempotent label docs sync tests ([#1992](https://github.com/stranske/Workflows/issues/1992)) ([d5fd721](https://github.com/stranske/Workflows/commit/d5fd721f4039f5c4222cf03167d6db358560a3cc))
* **maint-69:** open ops issue on sync failure ([#1977](https://github.com/stranske/Workflows/issues/1977)) ([256b29c](https://github.com/stranske/Workflows/commit/256b29ca07a2b8fd6f566f55097eabb674457f5b))
* **maint:** use published action versions in bootstrap workflow ([edf3125](https://github.com/stranske/Workflows/commit/edf3125455a1241f22f19042d43f2944144920f1))
* narrow workflow sync acceptance markers ([68841e0](https://github.com/stranske/Workflows/commit/68841e01bead5fe8d60e9fb4270b8865cb9def5f))
* narrow workflow sync acceptance markers ([01a009b](https://github.com/stranske/Workflows/commit/01a009b5d156fa17216d00d616909020fe69299e))
* pass OpenAI embeddings api key as SecretStr ([7761664](https://github.com/stranske/Workflows/commit/77616646727b5ff8a96e3ce74a8f19ecaff71502))
* pass OpenAI embeddings api key as SecretStr ([aa6f19a](https://github.com/stranske/Workflows/commit/aa6f19a0022e396aa2131cc4a78d77dcbfe320f6))
* pass OpenAI embeddings api key as string ([#2255](https://github.com/stranske/Workflows/issues/2255)) ([ee3ef5a](https://github.com/stranske/Workflows/commit/ee3ef5a07526baae974431e9fd40ad4a32895ed9))
* pass OpenAI embeddings api key correctly ([#2253](https://github.com/stranske/Workflows/issues/2253)) ([220e4d5](https://github.com/stranske/Workflows/commit/220e4d503270402f9ab647f40359b9ea770308d9))
* pass PR number to fingerprint persistence ([8daf535](https://github.com/stranske/Workflows/commit/8daf535b83dba502dfd0a290417f4856456bb536))
* pin reusable ci workflows checkout ref ([#2068](https://github.com/stranske/Workflows/issues/2068)) ([1495e2d](https://github.com/stranske/Workflows/commit/1495e2d71e292708d5b41da7cb6cec4f8f806ebd))
* prefer gpt-5.5 for chatgpt codex runs ([#2239](https://github.com/stranske/Workflows/issues/2239)) ([b88c06d](https://github.com/stranske/Workflows/commit/b88c06d19ecf49c441a01560aae61fe10a679b50))
* preserve label-only tracker matching ([#2120](https://github.com/stranske/Workflows/issues/2120)) ([f5e74e0](https://github.com/stranske/Workflows/commit/f5e74e0f1cdf95e8d237d12cdc63bbf53f1f6439))
* preserve metrics after partial parse errors ([44d51b7](https://github.com/stranske/Workflows/commit/44d51b72f58af2242821fae89108ea2c8d4d2d2c))
* preserve metrics after partial parse errors ([088fd4f](https://github.com/stranske/Workflows/commit/088fd4f8bd40479ac83452833a7442a4e4f30eb8))
* read pytest pythonpath configs ([#2226](https://github.com/stranske/Workflows/issues/2226)) ([1889240](https://github.com/stranske/Workflows/commit/18892408ec48b75a020f49435add3abec4be57c0))
* refine packaged test module detection ([#2225](https://github.com/stranske/Workflows/issues/2225)) ([d0a03fc](https://github.com/stranske/Workflows/commit/d0a03fccf2d7417ee2f6dd1179b0ad9cf42a39c1))
* refine test helper dependency detection ([#2222](https://github.com/stranske/Workflows/issues/2222)) ([edca117](https://github.com/stranske/Workflows/commit/edca1176fcce7cbb661e8b639c6f891863d460af))
* require coverage artifacts for coverage guard run ([#2164](https://github.com/stranske/Workflows/issues/2164)) ([c3f0074](https://github.com/stranske/Workflows/commit/c3f00747347439f9bc6f023734df6f8b7aa682c9))
* require tracker identity markers ([#2050](https://github.com/stranske/Workflows/issues/2050)) ([b68d433](https://github.com/stranske/Workflows/commit/b68d433a1f21a6bf420d98ccfad0c650606febb8))
* resolve pythonpath review debt ([#2232](https://github.com/stranske/Workflows/issues/2232)) ([b5491d8](https://github.com/stranske/Workflows/commit/b5491d83a1ef746a37e085ac8a6a80dc2ad62949))
* resolve remaining sync review debt ([6d24b9a](https://github.com/stranske/Workflows/commit/6d24b9a0fd855df3bcec9c55b9fbcd5e26fce02f))
* resolve reusable CI helper checkouts to the pinned ref ([#2346](https://github.com/stranske/Workflows/issues/2346)) ([901210f](https://github.com/stranske/Workflows/commit/901210fe0b09dec38d43c0756cc34c0dd1235330))
* resolve sync helper review debt ([610531f](https://github.com/stranske/Workflows/commit/610531f9d9f2892d22ae5b67df31d05ab3435e98))
* resolve sync helper review debt ([b683275](https://github.com/stranske/Workflows/commit/b683275a9a32a1b8253fc620f9ed3c7584532322))
* resolve sync review followup markers ([c2065bd](https://github.com/stranske/Workflows/commit/c2065bdf597d9e9c08e3cb59a15cd88db4686443))
* resolve sync tracker review debt ([e863c86](https://github.com/stranske/Workflows/commit/e863c860e6d4fffdf2863adf489ae914ad6e3306))
* resolve sync tracker review debt ([bb4d1b9](https://github.com/stranske/Workflows/commit/bb4d1b95248c758f62874494bc115639ed1c7ea8))
* resolve synced API client review debt ([#2250](https://github.com/stranske/Workflows/issues/2250)) ([47cc9bb](https://github.com/stranske/Workflows/commit/47cc9bbc8365faa6f0c7869fd64c1e69a6eda20d))
* resolve synced review debt ([#2248](https://github.com/stranske/Workflows/issues/2248)) ([28ef54c](https://github.com/stranske/Workflows/commit/28ef54ccfac96ef4899536d18eb5b76f6563b29f))
* resolve synced script type hygiene ([551f804](https://github.com/stranske/Workflows/commit/551f804fa083ed5003866b4a391ded2379d05835))
* resolve synced typecheck and gate summary failures ([c989974](https://github.com/stranske/Workflows/commit/c989974d7f676d3acbb6ccaf0e667afa6aca0184))
* resolve WORKFLOWS_STEWARD from env or module location in round2_runner ([#2331](https://github.com/stranske/Workflows/issues/2331)) ([6f80da4](https://github.com/stranske/Workflows/commit/6f80da4f87b9ff818b8fbaa86cce36dbba243058))
* retain langsmith fleet rollup artifact ([#2424](https://github.com/stranske/Workflows/issues/2424)) ([4744865](https://github.com/stranske/Workflows/commit/4744865dd6e59bcbaf6e43dd8e4ae8e9b1c136ce))
* route lock-held instructions to skip in keepalive worker gate ([#2330](https://github.com/stranske/Workflows/issues/2330)) ([af245c2](https://github.com/stranske/Workflows/commit/af245c261bf995439400564d4fccb0c4e97c9f3f))
* sanitize auto-pilot LangSmith env exports ([#2125](https://github.com/stranske/Workflows/issues/2125)) ([93a6c29](https://github.com/stranske/Workflows/commit/93a6c29c9fec486356cf5dd0a01db40177708efd))
* satisfy reusable ci scope mypy ([66e29b2](https://github.com/stranske/Workflows/commit/66e29b2a304168c228987840175c7df26ad0c45f))
* satisfy reusable ci scope mypy ([06166d9](https://github.com/stranske/Workflows/commit/06166d9c0dd483d037c66304a4c5c7abbfb97776))
* satisfy sync criterion ruff lint ([72e3bb4](https://github.com/stranske/Workflows/commit/72e3bb479439dbdbe8cd015608f74b24e07aad9e))
* satisfy sync criterion ruff lint ([ec518ad](https://github.com/stranske/Workflows/commit/ec518adbf5e29242eb50617bbd7c96fb83a1b30c))
* **selftest:** treat skipped zero-scenario runs as a clean pass ([#2307](https://github.com/stranske/Workflows/issues/2307)) ([a2c839a](https://github.com/stranske/Workflows/commit/a2c839aa3e3541272cb988485fe6a7c3c70d853b))
* simplify embedding provider model support ([#2252](https://github.com/stranske/Workflows/issues/2252)) ([476290c](https://github.com/stranske/Workflows/commit/476290c36aed3e2138298ba6fcb571368eeeac08))
* size round-2 subprocess timeout to full multi-turn budget ([#2334](https://github.com/stranske/Workflows/issues/2334)) ([8eb8a86](https://github.com/stranske/Workflows/commit/8eb8a86f78937299d69cc95504a1973c6f57d58f)), closes [#2326](https://github.com/stranske/Workflows/issues/2326)
* skip trip-planner vendored node modules sync ([#1969](https://github.com/stranske/Workflows/issues/1969)) ([809ee94](https://github.com/stranske/Workflows/commit/809ee94a1e15f0f65008fd6b2c838c22cb75559a))
* spawn agent in new session and use killpg to terminate process group ([#2333](https://github.com/stranske/Workflows/issues/2333)) ([6e7d3ab](https://github.com/stranske/Workflows/commit/6e7d3ab4465a0bdad12a9e46e10d4f43321fa108))
* sync gate summary helper to consumers ([#2427](https://github.com/stranske/Workflows/issues/2427)) ([dc55958](https://github.com/stranske/Workflows/commit/dc55958f8d7dd9eae35af202193df0d24be23eb0))
* sync reference pack helper to consumers ([d157bc1](https://github.com/stranske/Workflows/commit/d157bc1d800b30bf9b0da3d2927da1176342ed70))
* sync reference pack helper to consumers ([d2051ad](https://github.com/stranske/Workflows/commit/d2051ad8b2f401a0d313668e25d9ab3435611d26))
* **sync:** keep Template create-only workflows current ([a4968aa](https://github.com/stranske/Workflows/commit/a4968aaf2fff456b333f4874cd94e3f8b796ffa1))
* **sync:** manage docs/SETUP_CHECKLIST.md via the consumer sync manifest ([#2168](https://github.com/stranske/Workflows/issues/2168)) ([6c539be](https://github.com/stranske/Workflows/commit/6c539bea3232ae494d4d23f623a46ee5331965ad))
* **sync:** retire legacy consumer orchestrator ([#2163](https://github.com/stranske/Workflows/issues/2163)) ([08607f6](https://github.com/stranske/Workflows/commit/08607f6553ee4b376326c59385f0164b9c6f20f1))
* **templates:** add error_classifier.js to sparse-checkout in 5 consumer workflows ([#2398](https://github.com/stranske/Workflows/issues/2398)) ([07e521b](https://github.com/stranske/Workflows/commit/07e521b5044e75c746fbee37c8fc354ff083ecaf))
* **template:** unblock consumer-repo bootstrap (default_workflow_permissions, ci.yml pull_request trigger, guard allowlist) ([#2157](https://github.com/stranske/Workflows/issues/2157)) ([fe0dbbb](https://github.com/stranske/Workflows/commit/fe0dbbbbb2378c1f1cf22640d24ede4531ee84f7))
* unblock app baseline kit typecheck ([#2215](https://github.com/stranske/Workflows/issues/2215)) ([b902b42](https://github.com/stranske/Workflows/commit/b902b42fb1c8f19fcd1312115f23807508bc90f5))
* unblock dev version sync freshness reporting ([#1974](https://github.com/stranske/Workflows/issues/1974)) ([f9dbb10](https://github.com/stranske/Workflows/commit/f9dbb105cb3a639f83224500489fb7eb93155a2c))
* unblock renovate workflow updates ([#2426](https://github.com/stranske/Workflows/issues/2426)) ([dc781a8](https://github.com/stranske/Workflows/commit/dc781a85f1c12baa089f264e7fb25ea06b690857))
* unblock sync template gate failures ([#2217](https://github.com/stranske/Workflows/issues/2217)) ([6c97b27](https://github.com/stranske/Workflows/commit/6c97b27fb653923bd430cdd0f35ffdc27d00d95f))
* use canonical setup checklist maintenance link ([#2216](https://github.com/stranske/Workflows/issues/2216)) ([e2f4fde](https://github.com/stranske/Workflows/commit/e2f4fde21ac787772c8e9f4f8e551498bc543ade))
* use local eligibility action in workflows ([#2116](https://github.com/stranske/Workflows/issues/2116)) ([c5924e6](https://github.com/stranske/Workflows/commit/c5924e6ede6ca3e151e5d24dd09bd3986d9d0483))
* **verifier:** floor verdict at CONCERNS when CI failed on merge commit ([#2271](https://github.com/stranske/Workflows/issues/2271)) ([ec5fd58](https://github.com/stranske/Workflows/commit/ec5fd5862013c03c29f16e36d91bee45807f690a))
* **verifier:** include retry classifier in sparse checkouts ([c5ae1f5](https://github.com/stranske/Workflows/commit/c5ae1f5f7370504f74ee475b197117cb1824c739))
* **verifier:** pass checked PR number to reusable run ([e44246e](https://github.com/stranske/Workflows/commit/e44246ec1cdcfdccaf8c5e28ef7f42b87dce0ad4))
* **workflows:** error_classifier.js in root sparse-checkouts (+ green up the two pre-existing CI failures) ([#2402](https://github.com/stranske/Workflows/issues/2402)) ([494a262](https://github.com/stranske/Workflows/commit/494a2620485b7c18b3b77be62e329bb8504825d6))

## [Unreleased]

### Added
- Repo-review subsystem: weekly preflight workflow plus the `scripts/repo_review_evaluator.py`, `scripts/repo_review_issue_quality.py`, and `scripts/upload_repo_review_issues.py` pipeline. Reviews must now carry semantic content, evidence traces, process-chain checkpoints, a duplicate-detection guard, and a freshness check before any issues are filed; the contract is documented in `docs/ops/REPO_REVIEW_PROCESS.md`.
- Sync/Dependabot campaign queue (`maint-82-sync-dependency-campaign.yml` + `.github/scripts/sync_dependency_campaign.js`): the campaign issue is now the durable queue for sync and dependency-bot cleanup, with claim-leases, source-review history, source-freshness tracking, and parse contracts so concurrent sweeps don't race or auto-close active campaigns.
- Bot-comment authentication coverage: `.github/scripts/bot_comment_auth_coverage.js` plus reusable auth-policy knob in `reusable-bot-comment-handler.yml` track which app/auth path each bot comment used, with hard-block enforcement gated behind eligibility evidence.
- Verifier and Codex CLI freshness monitoring: `health-76-codex-cli-freshness.yml` plus `scripts/check_codex_cli_freshness.py`, with verifier ledger, setup preflight, follow-up policy metrics, and legacy-model warning suppression in `reusable-agents-verifier.yml`.
- Workflow action-pin contract enforced by `scripts/check_workflow_action_pins.py` (PR #1925), so reusable and first-party workflows pin third-party actions to commit SHAs consistently.
- GitNexus optional cross-repo indexing fleet (`docs/ops/GITNEXUS.md`, `docs/ops/bin/gitnexus_fleet.sh`) for opportunistic blast-radius checks against the canonical repo set.
- Release workflow now refreshes the floating `v1` tag on every `v1.x` release, and the floating-tag maintenance job also runs when a `v1.x` release is published.
- Tests cover creating the floating `v1` tag when it does not yet exist, ensuring it points to the latest `v1.x` release.
- Documentation now outlines the recommended versioning strategy, including when to use pinned (`@v1.0.0`) versus floating (`@v1`) tags in both the README and Integration Guide.
- Compatibility policy captured in `COMPATIBILITY.md`, including deprecation timelines and the two-major support window.
- Gate now emits an `autofix_gate_failure` repository dispatch when it fails, providing a hook that consumer workflows (or the new dispatch handler) can use to trigger the Agents Autofix Loop with the same payload so Codex/Claude reroutes execute even for PR-only Gate runs.

### Changed
- Weekly metrics pipeline rewritten end-to-end: `agents-weekly-metrics.yml` plus new `weekly_metrics_artifacts.js` and `weekly_metrics_download_manifest.js`, and `aggregate_agent_metrics.py` extended with parse attribution, NDJSON keepalive repair, artifact-id preservation, bounded artifact selection, and a download manifest.
- Consumer-sync hardening across `maint-68-sync-consumer-repos.yml`, `maint-71-merge-sync-prs.yml`, and `health-67-integration-sync-check.yml`: header-aware diff, run-report contracts, drift-issue-body assembly, and token diagnostics in `check_consumer_sync_drift.py`.
- Workflow Python pinned to 3.12 across the fleet; legacy `CODESPACES_WORKFLOWS` token paths retired in favor of canonical app-auth and the bot-comment wrapper now prefers the GitHub App client ID.
- `docs/INTEGRATION_GUIDE.md` quick-setup now points new consumers at the current default surface (`agents-80-pr-event-hub.yml`, `agents-81-gate-followups.yml`, `agents-verifier.yml`, `pr-00-gate.yml`, `AGENTS.md`, `CLAUDE.md`) instead of the retired `agents-orchestrator.yml` / `agents-pr-meta.yml` pair, with a regression test under `tests/docs/`.

### Fixed
- Integration-Tests sync drift (#1756): `autofix-versions.env` realignment landed via #1971, restoring `maint-69-sync-integration-repo.yml` push success after a 14-day stuck window. The drift detector now passes cleanly.
- Auto-pilot workflow now creates PRs automatically when `agents:auto-pilot` label is added. Previously, the issue intake workflow was forcing "invite" mode for issue events, causing branch creation without PR creation. Fixed by adding `force_mode: true` to the reusable workflow call, allowing the `mode: "create"` parameter to be respected even for issue-triggered events. This resolves the issue where users had to manually create PRs despite auto-pilot being enabled.

### Breaking changes
- None. Breaking changes will be prefixed with **BREAKING** and scheduled in line with the compatibility policy.

## [1.0.0] - 2024-12-16

### Added

#### Workflows (36 files)
- **CI Workflows**: `ci-python`, `ci-cosmetic`, `ci-gate`
- **Health Checks**: `health-40-*` through `health-50-*` (8 workflows)
- **Maintenance**: `maint-45-*` through `maint-60-*` (10 workflows)
- **Agent Orchestration**: `agents-*` (11 workflows)
- **Reusable Workflows**: Python CI, Docker CI, autofix, agents, issue bridge

#### Composite Actions (12)
- `autofix/` - Automated code formatting
- `python-setup/` - Python environment setup
- `coverage-delta/` - Coverage tracking
- `keepalive-gate/` - Keepalive validation
- And 8 more supporting actions

#### Scripts
- 49 helper scripts in `.github/scripts/`
- 19 standalone tools in `scripts/`
- Validation system: `check_branch.sh`, `dev_check.sh`, `validate_fast.sh`

#### Tests (316 total)
- 128 JavaScript tests
- 188 Python tests
- Comprehensive test fixtures for keepalive, agents, orchestrator

#### Documentation (63 files)
- CI system documentation
- Keepalive system guides
- Workflow templates and examples
- Archive of planning documents

#### Infrastructure
- Pre-commit hooks (black, ruff, yaml validation)
- Devcontainer configuration
- Issue templates (6 templates)

### Notes

This is the initial release of the standalone workflow system.
The system is designed to be reusable across multiple consumer repositories.
