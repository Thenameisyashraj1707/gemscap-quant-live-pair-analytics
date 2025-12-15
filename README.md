# Gemscap Quant Developer Assignment — Live Pair Analytics

This project implements a real-time quantitative analytics dashboard using live Binance Futures trade data.  
It demonstrates streaming data ingestion, time-based resampling, statistical pair analytics, and interactive visualization.

The system is designed to be modular, extensible, and robust while remaining aligned with the scope and intent of the assignment.

---

## Features

- Real-time ingestion of Binance Futures trade data via WebSocket
- Persistent storage of tick-level data using SQLite
- Time-based resampling at selectable resolutions (1s, 1m, 5m)
- Pair analytics including:
  - OLS hedge ratio
  - Spread computation
  - Z-score calculation
  - Rolling correlation
  - Augmented Dickey-Fuller (ADF) test for stationarity
- Configurable Z-score alerting
- Interactive visualizations using Plotly
- CSV export of analytics and raw tick data

---

## Architecture Overview

The application is organized into modular components for clarity and maintainability:

```text
src/
├─ ingestion.py      # WebSocket ingestion & orchestration
├─ backfill.py       # Optional historical data backfill (REST klines)
├─ db.py             # SQLite storage and queries
├─ analytics.py      # Resampling and statistical analytics
├─ utils.py          # Timeframe rules and helpers
├─ export_utils.py   # CSV export helpers
app.py               # Streamlit frontend
```

This structure ensures separation of concerns between data ingestion, storage, analytics, and presentation.

---

## Data Flow

1. Live trades are streamed from Binance Futures WebSocket endpoints.
2. Trades are stored as tick-level data in a local SQLite database.
3. Tick data is resampled into OHLC bars based on the selected timeframe.
4. Pair analytics are computed on resampled close prices.
5. Results are visualized and updated in near real-time through Streamlit.

---

## Notes on High-Frequency Data

At very high frequencies (e.g., 1-second bars), some statistics such as rolling correlation may occasionally appear as `NA`.

This is expected behavior and occurs when:
- There is insufficient data to compute the rolling window
- One of the series has near-zero variance over the window

The application intentionally avoids forcing values to preserve statistical correctness.

---

## Requirements

- Python 3.10+ recommended
- Windows / macOS / Linux

---

## Setup (Windows PowerShell)

```powershell
python -m venv .venv
.\.venv\Scripts\activate

python -m pip install --upgrade pip
pip install -r requirements.txt
```

Open the application in your browser at:

http://localhost:8501

---

## Assumptions and Design Choices

- SQLite was chosen for simplicity and reliability within the scope of the assignment.
- Backfilling is optional and used to ensure sufficient historical context for higher timeframes (e.g., 5m).
- Analytics are computed only when enough data points are available to avoid misleading results.
- The UI prioritizes clarity and transparency of statistical behavior over aggressive smoothing or interpolation.

---

## Use of ChatGPT / LLMs

ChatGPT was used as a development aid during this assignment for:

- Debugging runtime issues and handling edge cases (e.g., insufficient data for rolling statistics)
- Structuring the Streamlit application and improving code modularity
- Validating analytical logic such as OLS hedge ratio, rolling correlation behavior, and z-score interpretation
- Improving robustness around data ingestion, historical backfilling, and time-based lookback handling

All core design decisions, analytical logic, and implementation choices were made deliberately by the author.  
ChatGPT was used as a supportive tool, similar to documentation or online references, and not as a substitute for independent reasoning.

---

## Example Prompt Used with ChatGPT

Below is a representative prompt illustrating how ChatGPT was used during development.  
This is not an exhaustive conversation log, but reflects the level and intent of interaction.

**Prompt:**

> I am building a Quant Developer assignment using live Binance Futures data.
>
> Requirements:
> - Stream real-time trade data using WebSockets
> - Store tick data in a local database
> - Resample ticks into configurable timeframes (1s, 1m, 5m)
> - Compute pair analytics including hedge ratio (OLS), spread, z-score, rolling correlation, and ADF test
> - Build an interactive Streamlit dashboard with charts, alerts, and CSV export
> - Handle cases where insufficient data leads to NA values correctly (do not force values)
>
> Please help me:
> - Design a clean project architecture
> - Debug NA issues caused by rolling windows
> - Add historical backfill so higher timeframes (e.g., 5m) work immediately
> - Ensure the solution aligns strictly with the assignment requirements

ChatGPT was used to discuss architecture, validate statistical behavior, debug edge cases, and improve clarity.  
Final implementation decisions and validation were performed independently.
```