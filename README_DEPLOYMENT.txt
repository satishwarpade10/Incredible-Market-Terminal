# Incredible Market Terminal — Multi-factor Precision Engine Release

## Files
Deploy these five Python files together in the same application directory:
- `app.py`
- `fin1.py`
- `firebase_login.py`
- `payment_api.py`
- `precision_engine.py` (new module imported by fin1.py)

Do not deploy only fin1.py: the new `precision_engine.py` module is required.


## GitHub replacement — can you delete the previous files?

**Do not delete the whole GitHub repository or all the old files.** Your website is currently deployed from this repository, so keep the repository structure and supporting files.

For this release, update the existing files in the repository's application root as follows:

| GitHub file | What to do |
|---|---|
| `app.py` | Replace with the new `app.py` from this ZIP |
| `fin1.py` | Replace with the new `fin1.py` from this ZIP |
| `payment_api.py` | Replace with the new `payment_api.py` from this ZIP |
| `firebase_login.py` | Replace with the new `firebase_login.py` from this ZIP |
| `precision_engine.py` | **Add this new file** — it did not exist in the previous release |

### Keep these existing items
- `.github/` and its workflow files
- `android/`
- `README.md` (unless you separately intend to update the repository's main project description)
- `requirements.txt` and any other dependency/install files
- Render configuration files, start scripts, environment configuration examples, and other support modules
- Any other files used by the Android app or deployment workflow

Do not delete a file merely because it is not included in this ZIP. This ZIP contains the five Python application files needed for this code update, not a complete replacement of every repository asset.

### Safer update sequence (recommended)
1. In GitHub, open the repository and confirm you are on the `main` branch.
2. Download a backup of the current repository or create a backup branch before editing.
3. Upload the four replacement Python files and the new `precision_engine.py` into the same folder where the current `app.py` and `fin1.py` are located. Use the exact filenames shown above.
4. Commit the changes to `main` only after all five files are present.
5. Check the Render deployment logs and the website after deployment. Confirm login, admin access, all paid modules, scanner results, payment status and Android-related files/workflows remain intact.
6. If deployment fails, restore the previous versions from the backup branch/commit.

**When may old files be deleted?** Only delete an old/duplicate Python file if you have confirmed that no import, Render start command, GitHub Action, Android build process or other script uses it. Do not delete `.github/`, `android/`, `requirements.txt`, Render configuration, or other support files as part of this update.

**Important:** Replacing files in GitHub can trigger an automatic Render deployment. Make a backup first. Do not change or delete Render environment variables, Firebase credentials, Razorpay credentials, webhook settings or existing start commands as part of this file replacement unless a separate instruction specifically requires it.

## Implemented in this release
### Multi-factor research enrichment
- Market regime proxy: Nifty 50 3-month return and price vs 50-day average.
- India VIX level and simple low/moderate/elevated volatility category, where Yahoo Finance returns data.
- Sector mapping and sector-index proxy return vs Nifty over 3 months.
- Sector breadth: percentage of the stocks in the *current scan universe* above 50-DMA, with sample count. This is not full NSE sector constituent breadth.
- Individual stock 3-month return relative to its mapped sector proxy.
- Company fundamentals and valuation context from Yahoo Finance: revenue/earnings growth, margins, ROE, debt/equity, PE, forward PE and price/book.
- Sector-relative fundamental quality composite for the Investment engine.
- Stock-specific news headline retrieval and conservative keyword catalyst flag.
- F&O option-chain snapshot fields (nearest expiry, call/put open interest, PCR) when Yahoo Finance provides a chain.
- Separate F&O intraday, F&O positional, Swing and Investment engine labels and a ranked top-10 display.
- Admin candidate submissions include factor evidence; public recommendation response exposes only a safe allowlist.
- A simple chronological 70/30 holdout diagnostic on selected stocks, with horizon and estimated round-trip cost input.
- Recommendation alert evaluator for stop loss, target 1, target 2, ATR-based ratcheting trailing stop, and a trusted reversal signal.
- Before-login and role-specific account display; Swing 1–20 and Investment 1–30 ranges; recommendation panel before scan controls.

## External feed integration required for continuous exit monitoring
The backend now provides:
`POST /recommendations/price-update`

Configure `MARKET_DATA_WEBHOOK_SECRET` in the payment API environment. A licensed market-data worker must POST JSON such as:
```json
{
  "source": "your_licensed_feed",
  "prices": {"HDFCBANK.NS": 1700.5, "TCS.NS": 3900.0},
  "reversal_signals": {"HDFCBANK.NS": false}
}
```
with header `X-Market-Feed-Secret: <same secret>`.
Alternatively, an authenticated admin Firebase ID token can call the endpoint. The endpoint evaluates existing published recommendations and writes alert records. **This release does not create or host the market-data worker, broker feed, scheduler, push/SMS delivery or feed licence.** Without that external worker sending fresh prices, exit monitoring is not continuous. Reversal alerts require the worker to supply a trusted `reversal_signals` value.

## Data quality and limitations — read before production use
- Yahoo Finance data is a public data source and may be delayed, incomplete, rate-limited or unavailable. It is not a licensed NSE real-time feed.
- Some Yahoo Finance sector proxy symbols may not resolve. The corresponding sector data is marked unavailable.
- Sector breadth is measured only over the symbols included in the current scan, not all NSE-listed constituents.
- Sector classification is a maintained symbol map; unclassified symbols are labelled `Unclassified`.
- News catalyst scoring is a keyword heuristic over returned headlines, not verified event classification or a trained sentiment model. Manually verify material news.
- Yahoo Finance may not return NSE stock option chains. Missing OI/chain values remain unavailable. Do not use this as an options premium/strike recommendation engine.
- Fundamentals may be stale or incomplete; values are shown as context and Investment scoring uses sector-relative ranks of available metrics. This is not a full forensic financial-statement or intrinsic-valuation model.
- Holdout validation is a basic fixed-rule 70/30 chronological diagnostic. It is not a full walk-forward parameter study, portfolio backtest, survivorship-bias-free test or independent audit. It does not validate a 50% win-rate target.
- Exit evaluator supports SL, T1, T2, ATR-based trailing stop and externally flagged reversal. It does not send SMS/push alerts itself or issue session-close reminders.
- `SG-INCRMT` SMS sender header requires Indian DLT registration, approved templates and an SMS provider configured for that header. It cannot be changed by Python code or Firebase Phone Auth alone.

## Required production configuration
Keep existing Render start commands and existing Firebase/Razorpay secrets unchanged. Add a strong random `MARKET_DATA_WEBHOOK_SECRET` only if a licensed market-data worker will call the price-update endpoint. Never commit the secret to GitHub.

## Validation performed in this build environment
- Python syntax compilation passed for all five files.
- Mocked multi-factor enrichment test passed.
- Synthetic chronological holdout helper test passed (the sample test is only a code smoke test, not a strategy-performance claim).
- Live Yahoo Finance, Firebase, Firestore, Razorpay, Render, SMS, browser and licensed feed integration tests were not possible here. The API was syntax-checked but not run against your production Firestore.
- Back up the current live deployment and test in a staging copy before replacing production files.
