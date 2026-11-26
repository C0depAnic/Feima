# Protocol provenance and acknowledgements

The Linux implementation was developed by investigating behavior and data
associated with the device's original Windows configuration application
(`keyboardtool.exe`) and its `F_K12.json` layout data. Protocol notes in
`feima_usb.py` retain relevant operation codes and relative virtual addresses
from that investigation.

The included files are the Python/shell implementation and JSON example
profiles supplied by the maintainer. No original Windows executable, driver,
vendor UI artwork or vendor source file is bundled. `F_K12.json` itself is not
included. The original software author's identity and a definitive vendor
project URL have not been verified for this package, so no attribution is
invented here. Add a verified credit if it becomes available.

Maintainer: Igor Kovač. Development assistance: OpenAI ChatGPT.

Python, Tcl/Tk and optional Pillow are external dependencies under their own
licenses; they are not redistributed in this source archive. References to
FeiMa / F_K12 / SDINNOVATION identify the tested hardware, not an official
endorsement. See `ASSETS.md` for the separate illustration status.
