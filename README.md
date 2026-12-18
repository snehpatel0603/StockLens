# StockLens

Equity research with historical returns and reproducible model evaluation.

## Run locally

From the repository root with Python 3.12 installed, run the following. On Windows use `py -3.12` for the first command and `.venv\Scripts\Activate.ps1` for the second in PowerShell.

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
python -m stocklens.ingest demo
python -m pytest -q
python -m uvicorn stocklens.api:app --port 8866
```

Open [StockLens](http://127.0.0.1:8866/) and try `DEMO` or `Example Energy`. [OpenAPI docs](http://127.0.0.1:8866/docs) include interactive requests. Demo prices are deterministic simulated weekdays through 2024. They do not describe actual securities.

## Import your own history

Use permitted USD daily data with one row per trading session. Supply a full snapshot each time, including at least ten years for all return periods.

```csv
date,close,adjusted_close
2024-01-02,100.00,98.50
2024-01-03,102.00,100.47
```

```bash
python -m stocklens.ingest csv ACME "Acme Example" "Local file" data/acme.csv
```

Each import replaces that symbol atomically. Duplicate dates, nonpositive or nonfinite prices, future dates and empty inputs fail. Run from the same directory or set `STOCKLENS_DB` to an absolute database path for both processes. Never commit data or keys.

## Architecture

```mermaid
flowchart LR
  CSV[Daily CSV or demo] --> Ingest[Validate daily bars]
  Ingest --> DB[(SQLite)]
  DB --> API[FastAPI]
  API --> Returns[Annualized returns and drawdown]
  API --> Model[21-row ridge baseline]
  API --> UI[Browser dashboard]
```

- `GET /api/search?q=energy` searches imported companies and tickers.
- `GET /api/research/DEMO` returns the last raw closing price with its date, source, adjusted-price metrics and research model results. Returns are fractions. Each anniversary uses the preceding available close within seven days and actual elapsed days. Missing history gives null. Drawdown is relative to the peak adjusted close in the imported history.
- Adjustment quality depends on the provider. Include splits and dividends to measure total returns. No live provider, trading calendar validation, valuation model or trading recommendations are included.

See [ML handoff](MODEL.md) before replacing the baseline.
