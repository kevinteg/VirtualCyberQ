# VirtualCyberQ

VirtualCyberQ is a Python emulator for the [BBQ Guru CyberQ WiFi](https://www.bbqguru.com/) temperature controller. It exposes the hardware XML/HTTP device API on one port and a separate JSON admin API on a second port so tests can drive physics, time, and faults deterministically.

External CyberQ clients (such as `ha_cyberq` or `CyberQInterface`) point at the device plane unchanged. Both this repo and downstream client test suites control simulation state and inject failures through the admin plane.

## Quickstart

### Install

```bash
pip install -e '.[dev]'      # from a checkout, with dev tooling
# or, once released:
pip install virtual-cyberq
```

### Run the emulator

```bash
virtual-cyberq
```

Common options:

```bash
virtual-cyberq \
  --device-port 8080 --admin-port 9000 \
  --seed 42 --speed 600 \
  --scenario brisket_with_flaky_wifi \
  --persona 3.1
```

`--speed` sets clock acceleration in simulated seconds per wall-second (`0` freezes the clock for manual stepping). `--scenario` accepts a builtin scenario name, a YAML path, or inline YAML. Run `virtual-cyberq --check` to validate ports, firmware persona, and scenario before starting servers.

### Docker

```bash
docker run --rm -p 8080:8080 -p 9000:9000 ghcr.io/kevinteg/virtualcyberq --seed 42
```

Or with Docker Compose:

```bash
docker compose -f docker/docker-compose.yml up
```

## The two-plane model

The core package (state model, thermal engine, control loop, virtual clock, seeded RNG, fault registry, and XML serializers) imports no web framework.

```
                        +-----------------------------------------------+
   CyberQ clients  ---> |  DEVICE PLANE  (:8080)                        |
   (ha_cyberq,          |  GET /status.xml /all.xml /config.xml, /      |
    CyberQInterface,    |  POST / (+ *.htm, /status.xml) [XML, no auth] |
    proxy-repo tests)   +-----------------------+-----------------------+
                                                | reads/writes DeviceState
                        +-----------------------v-----------------------+
   Tests / CI      ---> |  CORE (framework-agnostic)                    |
   (this repo &         |  DeviceState . ThermalSim . ControlLoop .     |
    proxy repo)         |  VirtualClock . SeededRNG . FaultRegistry .   |
                        |  XML serializers . ScenarioRunner             |
                        +-----------------------^-----------------------+
                                                | drives/inspects
                        +-----------------------+-----------------------+
   Tests / operators -> |  CONTROL PLANE (:9000) [JSON, OpenAPI]        |
                        |  /__admin/state /time /faults /scenario /rng  |
                        +-----------------------------------------------+
```

One injectable virtual clock and one seeded RNG drive the entire simulation. The same seed and scenario produce a byte-identical output stream in CI.

## Point your CyberQ client at it

Configure your CyberQ client or proxy to connect to `http://localhost:8080`.

The device plane implements `GET /status.xml`, `GET /all.xml`, `GET /config.xml`, the root HTML page, and form `POST /` writes. It emits `nutcstatus` and `nutcallstatus` XML with temperatures in tenths of degrees Fahrenheit, `OPEN` for open probes, 0..7 status enums, and no authentication. Nothing from the admin plane appears on this port.

```bash
curl http://localhost:8080/status.xml
```

For a factory unit with no probes plugged in, `status.xml` and `all.xml` are byte-identical to real firmware 1.7 hardware (including CRLF line endings, trailing spaces, and response headers `Content-Type: text/xml`, `Cache-Control: no-cache`, `Connection: close`, and no `Server` header).

## Choose a firmware version

Select which firmware persona to emulate:

```bash
virtual-cyberq --list-personas          # 1.7 [verified], 2.3, 3.1 [documented]
virtual-cyberq --firmware 3.1           # emulate firmware 3.1 (default: 1.7)
```

At runtime, switch or query firmware through the admin plane (`GET /__admin/personas`, `POST /__admin/persona`) or a scenario `persona:` field. Firmware 1.7 is byte-verified against hardware. Personas 2.3 and 3.1 model the documented shutdown behavior (turning the blower off instead of dropping setpoint to 32 F) and reuse the 1.7 wire format.

## The control / admin API

The control plane serves JSON and OpenAPI under `/__admin` on port `9000` by default. Interactive docs live at `http://localhost:9000/__admin/docs`, with the schema at `/__admin/openapi.json`.

Use it to inspect or mutate state, load scenarios, scale or freeze time, inject faults, seed the RNG, snapshot state, and read the request journal:

```bash
curl http://localhost:9000/__admin/health
curl http://localhost:9000/__admin/state
curl -X POST http://localhost:9000/__admin/time/advance -d '{"seconds": 3600}' -H 'content-type: application/json'
curl -X POST http://localhost:9000/__admin/faults       -d '{"id":"http.error","params":{"status":500},"count":2}' -H 'content-type: application/json'
```

The same operations are available in-process through `AdminClient` and `Simulation`. See [`examples/`](examples/) for `run_local.py`, `drive_a_cook.py`, and `inject_faults.py`.

## Use it in your test suite (pytest plugin)

Installing the package auto-registers a `pytest11` plugin that provides fixtures to external repos. Enable it in `conftest.py`:

```python
# conftest.py
pytest_plugins = ["virtualcyberq.testing.pytest_plugin"]
```

Write tests against a virtual device with ephemeral ports and a frozen deterministic clock:

```python
import httpx

def test_proxy_reads_pit_temp(cyberq, cyberq_url):
    cyberq.sim.set_pit_temp_f(225.0)
    r = httpx.get(f"{cyberq_url}/status.xml")
    assert r.status_code == 200
    assert "<COOK_TEMP>2250</COOK_TEMP>" in r.text        # tenths-degF on the wire

@pytest.mark.cyberq(seed=7, scenario="flaky_wifi")
def test_proxy_survives_500s(cyberq, cyberq_url):
    cyberq.admin.faults.inject("http.error", status=500, count=2)
```

Available fixtures: `cyberq` (function-scoped harness), `cyberq_session` (session-scoped shared server), `cyberq_url` (device base URL), and `cyberq_admin` (`AdminClient`). See [`examples/proxy_repo_conftest.py`](examples/proxy_repo_conftest.py) for a starter file.

## Documentation

- [`docs/DESIGN.md`](docs/DESIGN.md): architecture, state model, control law, fault catalog, and admin API.
- [`docs/CYBERQ_PROTOCOL.md`](docs/CYBERQ_PROTOCOL.md): verified XML/HTTP wire contract.
- [`docs/scenarios.md`](docs/scenarios.md): scenario format and examples.
- Admin plane OpenAPI docs at `/__admin/docs`; device plane XSD schemas in `docs/`.

## Contributing

See [`CONTRIBUTING.md`](CONTRIBUTING.md) for dev setup, lint/type/test commands, and the rule keeping `core/` framework-agnostic. Changes are tracked in [`CHANGELOG.md`](CHANGELOG.md).

## License

[BSD-3-Clause](LICENSE). Every source file carries an SPDX header.
