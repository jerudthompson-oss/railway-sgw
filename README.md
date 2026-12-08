# railway-sgw

Several Railway services built from one repo. `start.py` picks which one runs
(set `APP` on the Railway service).

| Folder / file | `APP` | What it is |
|---|---|---|
| `props_lab/` | `props_lab` | **Prop Lab**: player and team prop trends site. Start at [props_lab/README.md](props_lab/README.md). |
| `cfb_live/` | `cfb_live` (default without `RESEND_API_KEY`) | Live college football player tracker with RB2 alerts |
| `cfb_research/` | – | One-off studies behind the RB2 alerts |
| `main.py`, `sgw_core.py`, `sgw_seen.py`, `ebay_comps.py` | `sgw` (default with `RESEND_API_KEY`) | SGW email worker |
| `start.py`, `Procfile`, `requirements.txt` | – | Shared Railway entry point |
