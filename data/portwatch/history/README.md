# PortWatch history for the case studies

Source: International Monetary Fund, PortWatch, Daily_Ports_Data (field `portcalls`, daily port calls) and
Daily_Chokepoints_Data (field `n_total`, daily transits), https://portwatch.imf.org. Fetched on 9 Dec 2026 with
`python3 -m experiments.fetch_portwatch_history` (only the ids and dates the case studies need; see
docs/EXPERIMENTS.md "Case studies: protocol"). The values are as returned by the service, not altered.

Reuse terms: IMF data may be reused and redistributed with attribution to the IMF as the source
(imf.org/en/about/copyright-and-terms, "The Use of IMF Data"). If you reuse these files, keep the source line above.

Files: `<event>_ports.csv` and `<event>_chokepoints.csv`, columns `date, id, name, value`. `MANIFEST.json` holds the
SHA-256 of every file; `experiments/case_studies.py` refuses to run if any file differs from it.
