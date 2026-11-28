# Contributing

Thanks for helping! This is a small project with no runtime dependencies. Let's keep it that way.

## Setup

```bash
git clone https://github.com/Aryan-136/tvbox-router.git
cd tvbox-router
python -m venv .venv && . .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
```

## Before you open a PR

```bash
ruff check .
pytest                                          # all unit tests, no device needed
TVBOX_SERIAL=100.x.y.z:5555 pytest -m live      # optional: read-only checks on a real box
```

- **Tests use a simulated box** (`tests/conftest.py::FakeBox`). If your change sends a new adb
  command, teach `FakeBox` to answer it and assert on `box.shells` / `box.scripts`.
- **Anything that changes the device** must be reversible or have an explicit undo command, and
  must default to a dry run when it can't be undone.
- **No secrets or real network data** in code, tests or screenshots. Use RFC 1918 example ranges
  such as `192.168.10.0/24` and locally administered MACs (`02:00:00:…`).
- If you change the report layout, regenerate the screenshots with
  `python scripts/make_demo_assets.py --png`.

## Adding a box model

Run `tvbox-router --json info` on the box and open an issue with the output (remove the IPs).
If the box needed different debloat packages, add them to `DEFAULT_REMOVE` in
`src/tvbox_router/debloat.py`.
