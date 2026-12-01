# Get Rich Slow

This is a automated scraper for value investing.

- scrapes the entire stock market for under valued companies
- automated email when scrape completes
- ticker data updated before each scrape
- pdf reporting
- raw .parquet data exported
- top 5 stocks by cash flow per share (CFPS) in the summary email

## Requirements

- Python 3.10 or newer
- [uv](https://docs.astral.sh/uv/) for Python and dependency management
- git
- (optional) a Gmail account, for the email summary

## 1. Clone the repo

```bash
git clone https://github.com/ZaneStanutz/get-rich-slow.git
cd get-rich-slow
```

## 2. Install uv

If you don't have uv yet:

```bash
# macOS / Linux
curl -LsSf https://astral.sh/uv/install.sh | sh

# Windows (PowerShell)
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

Restart your terminal, then check it works:

```bash
uv --version
```

## 3. Install dependencies

```bash
uv sync
```

This reads `pyproject.toml` and `uv.lock`, downloads Python 3.10 if you don't
have it (see `.python-version`), creates a virtual environment in `.venv/` and
installs the exact pinned package versions.

You don't need to activate the environment: `uv run` uses it automatically.
If you'd rather activate it yourself:

```bash
source .venv/bin/activate      # macOS / Linux
.venv\Scripts\activate         # Windows
```

## 4. Configure email (optional)

When a scrape finishes (or crashes) a summary is emailed through Gmail with the
PDF report attached. If these variables aren't set the scrape still runs, it
just skips the email.

1. Turn on 2-Step Verification for your Google account. App passwords need it.
2. Create an app password at <https://myaccount.google.com/apppasswords>.
   Google shows a 16 character password, copy it. Use this, **not** your normal Gmail password.
3. Set the environment variables:

| Variable             | Required | Description                                                       |
|----------------------|----------|-------------------------------------------------------------------|
| `GMAIL_ADDRESS`      | yes      | The Gmail account that sends the email                            |
| `GMAIL_APP_PASSWORD` | yes      | The app password from step 2                                      |
| `NOTIFY_EMAIL`       | no       | Where to send the summary. Defaults to `GMAIL_ADDRESS` (yourself) |

macOS / Linux: add these to `~/.zshrc` or `~/.bashrc`, then run `source ~/.zshrc`
(or open a new terminal):

```bash
export GMAIL_ADDRESS="you@gmail.com"
export GMAIL_APP_PASSWORD="abcd efgh ijkl mnop"
# export NOTIFY_EMAIL="someone.else@example.com"
```

Windows (PowerShell), saved for future sessions:

```powershell
setx GMAIL_ADDRESS "you@gmail.com"
setx GMAIL_APP_PASSWORD "abcd efgh ijkl mnop"
```

Never commit your app password to the repo. If it leaks, revoke it on the
app passwords page and create a new one.

## 5. Run the scrape

```bash
uv run python main.py
```

Each run:

1. Downloads the current list of NASDAQ, NYSE and AMEX stocks into `nasdaq_screener.csv`.
2. Calculates quality metrics (revenue and earnings growth, FCF / earnings, ROIC,
   net debt / FCF, debt / equity), a DCF valuation and cash flow per share for every ticker.
3. Filters the stocks that pass the quality screen and saves the results.
4. Emails a summary, including the 5 stocks with the highest cash flow per share.

### Try a quick test run first

A full scrape covers several thousand tickers and pauses between batches to
avoid Yahoo rate limits, so it takes roughly a day. To check your setup with 5
tickers instead, set `use_test_mode = True` in `main()` in `main.py`, then run it
as above. Set it back to `False` for a full scrape.

### Long runs

To keep a full scrape running after you close the terminal (macOS / Linux):

```bash
nohup uv run python main.py > output.log 2>&1 &
tail -f output.log
```

## Output

| Location                          | Contents                                                      |
|-----------------------------------|---------------------------------------------------------------|
| `results/raw/raw_<timestamp>.parquet`           | Metrics for every stock scraped                 |
| `results/filtered/filtered_<timestamp>.parquet` | Stocks passing the quality screen               |
| `results/pdf/stock_analysis_<timestamp>.pdf`    | PDF table of the filtered stocks (emailed too)  |
| `stock_analysis_backup.parquet`   | Progress saved after every batch, for recovering a crashed run |
| `getrich.log`                     | Detailed log, check here when something goes wrong            |

To open the results in Python:

```python
import pandas as pd
df = pd.read_parquet('results/filtered/filtered_<timestamp>.parquet')
```

## Troubleshooting

- **No email arrives**: check the run output for `GMAIL_ADDRESS or GMAIL_APP_PASSWORD not set`.
  Variables set in `~/.zshrc` only apply to terminals opened afterwards. Also check your spam folder.
- **`Username and Password not accepted`**: you're using your normal Gmail password, or the
  app password was revoked. Create a new app password.
- **Few or no results / many errors in `getrich.log`**: usually Yahoo rate limiting. Wait a
  while and run again, or increase `delay_between_batches` in `main.py`.
- **`uv: command not found`**: restart your terminal after installing uv, so it's on your `PATH`.
