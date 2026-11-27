# Validation of the English GitHub edition

Checked on 27 November 2026 in a Linux workspace, without a graphical display,
connected macropad or DDC/CI monitor:

- All 19 offline unit tests passed: the original 16 checks and three added
  English-edition regressions.
- Added checks cover English CLI help/dry runs, selecting legacy media
  assignments in the editor, English labels, unchanged serialized media IDs
  and matching USB media codes.
- Bash syntax checks passed for all four shell scripts.
- All Python source files parsed successfully.
- USB transport functions retain their original control flow and non-text
  constants. Only messages and visible labels were translated.
- The two example JSON profiles and optional character artwork are unchanged.

The existing GitHub workflow discovers the additional tests automatically.
Its next run will validate the uploaded English edition; no new GitHub run
was performed from this workspace.

No new GUI layout, monitor or physical-device test was possible here. Existing
screenshots document the earlier Serbian interface. They are labelled as such
in the README. Previous successful tests by the maintainer describe their
working local installation, which this separate GitHub update does not modify.
