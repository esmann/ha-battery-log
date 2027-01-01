# Tests

Run against the real Home Assistant release, with its official test harness
([`pytest-homeassistant`](https://pypi.org/project/pytest-homeassistant/)):

```bash
docker build -f tests/Dockerfile -t battery-log-test .
docker run --rm -v "$PWD:/work" battery-log-test            # all tests
docker run --rm -v "$PWD:/work" battery-log-test -k dead -v  # some, verbose
```

The same runs in GitHub Actions on every push. To test a newer Home Assistant,
bump `HA_VERSION` in `tests/Dockerfile` and `pytest-homeassistant` in
`requirements_test.txt` to the same version.

| File | Covers |
| --- | --- |
| `test_init.py` | discovery, battery kinds, low threshold, voltage range, entities, library suggestion, exclusion |
| `test_history.py` | button, services, local-time timestamps, average and prediction, undo/delete, shopping list, persistence |
| `test_start_level.py` | brand, starting level from the sensor or typed in, editing entries, brand list, old history |
| `test_ignore.py` | ignoring a device: totals, shopping list, Repairs, persistence, card API |
| `test_dead.py` | grace period, Repairs issue, recovery |
| `test_migration.py` | IEEE normalisation, ZHA→Z2M move, ignore, pick flow for non-Zigbee devices |
| `test_config_flow.py` | setup, YAML import, options, removal leaves nothing behind |
| `test_websocket.py` | the card's API and live updates |
| `test_library.py` | Battery Notes library matching |

Home Assistant fails a test when the integration uses a deprecated API, so these
also catch deprecations when bumping the version.
