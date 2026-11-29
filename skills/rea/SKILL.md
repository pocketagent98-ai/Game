# REA — Clean-Room Ephemeral APK Structural Inspector (`skills/rea`)

Inspired by the `morluto/rea` (MIT) structural analysis methodology, adapted strictly for **ephemeral, zero-leakage clean-room game engineering** on GitHub Actions runners.

## Non-Negotiable Rules
1. **Ephemeral Directory Only:** All temporary downloads and unpacked metadata live exclusively inside `/tmp/ephemeral_re/`.
2. **Metadata-Only Structural Scan:** Extracts ONLY abstract engineering metrics:
   - Activity / scene boot chain & screen count
   - Declared Android permissions & SDK/ad-network package hooks
   - Resource inventory counts (models/textures/audio/layouts — counts only, zero file copying)
3. **Zero Proprietary Leakage:** Never copies, commits, or uploads any `.apk`, `.xapk`, `.dex`, decompiled source, 3D mesh, texture, audio file, logo, or trademark string into the repository or build artifacts.
4. **Mandatory Instant Wipe:** `shutil.rmtree('/tmp/ephemeral_re', ignore_errors=True)` ALWAYS executes inside a `finally:` block AND via an `if: always()` GitHub Actions cleanup step.
