# Battery device library — credit

`library.json` in this folder is a copy of the **Battery Notes device library**,
created and maintained by **Andrew Jackson** and the Battery Notes community:

- Project: https://github.com/andrew-codechimp/HA-Battery-Notes
- Library docs: https://andrew-codechimp.github.io/HA-Battery-Notes/library
- License: MIT — see `LICENSE` in this folder (copyright notice preserved as required)
- Exact upstream commit and fetch date: `SOURCE.json`

Thank you to everyone who has contributed devices to it. **Missing or wrong
device? Please contribute it upstream to Battery Notes**, not here:
https://github.com/andrew-codechimp/HA-Battery-Notes/issues/new?template=new_device_request.yaml

As the author requests, Battery Log ships its own copy and never downloads the
library from the Battery Notes repository at runtime. Refresh the copy with
`python3 scripts/update_battery_library.py` before a release.
