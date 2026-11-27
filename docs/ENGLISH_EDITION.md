# English GitHub edition

This edition translates the interface and diagnostic text in Feima main,
Feima menu, the USB transport, the permission helper and cyber_light.
Existing local Serbian installations do not change unless their files are
replaced by this edition.

Compatibility is retained for profile JSON schema/version, filenames,
configuration paths, USB reports, acknowledgement timing and media-key
identifiers. Media labels are translated for display only. User-created menu
names and filenames remain as entered. The optional Serbian README is retained.
Documentation screenshots still show the original Serbian interface and are
explicitly labelled as such.

## Uploading the update

Upload the contents of this package into the root of the existing GitHub
repository. Replace files with the same paths, preserving the `docs` and
`tests` directory structure. No hidden files need uploading for this update;
the existing `.github` workflow continues to run the tests.

Suggested commit message: `Translate application interfaces to English`.

## Validation

Offline tests cover the original behavior plus English media-label selection,
legacy profile serialization and CLI help. Shell syntax and all Python files
are checked. Transport functions retain their original control flow and
non-text constants. No monitor, USB device or graphical display was available
for a new physical or visual check of this edition.
