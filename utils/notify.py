'''This is a module for emailing a summary when a scrape finishes.

   Sends through Gmail's SMTP server. Gmail requires an app password
   (not your normal password): https://myaccount.google.com/apppasswords

   Set these environment variables before running main.py:
     GMAIL_ADDRESS       the Gmail account sending the email
     GMAIL_APP_PASSWORD  the 16 character app password for that account
     NOTIFY_EMAIL        (optional) recipient, defaults to GMAIL_ADDRESS (email yourself)

   Example (e.g. in ~/.zshrc):
     export GMAIL_ADDRESS="you@gmail.com"
     export GMAIL_APP_PASSWORD="abcd efgh ijkl mnop"
'''
import logging
import os
import smtplib
from email.message import EmailMessage
from typing import Optional

import pandas as pd

from utils.safety import MIN_SAFETY_SCORE, get_safest_undervalued, build_safest_buys_analysis


logger = logging.getLogger(__name__)

SMTP_HOST = 'smtp.gmail.com'
SMTP_PORT = 587

SUMMARY_COLUMNS = ['ticker', 'safety_score', 'price', 'dcf_value', 'margin_of_safety', 'fcf_growth_used', 'implied_growth', 'below_net_cash', 'undervalued']

# How many stocks to list in the highest cash flow per share section
TOP_CFPS_COUNT = 5
CFPS_COLUMNS = ['ticker', 'sector', 'price', 'cash_flow_per_share', 'price_to_cash_flow']


def get_top_cash_flow_per_share(results_df: Optional[pd.DataFrame], count: int = TOP_CFPS_COUNT) -> Optional[pd.DataFrame]:
  """Get the stocks with the highest cash flow per share across the whole scrape.

  Args:
      results_df: every stock that returned metrics, or None if there were no results
      count: how many stocks to return

  Returns:
      The top stocks with a price / cash flow column added, or None if no CFPS was calculated.
  """
  if results_df is None or 'cash_flow_per_share' not in results_df.columns:
    return None

  top = results_df.dropna(subset=['cash_flow_per_share']).nlargest(count, 'cash_flow_per_share').copy()
  if top.empty:
    return None

  # P/CF gives context: a high CFPS often just reflects a high share price
  if 'price' in top.columns:
    top['price_to_cash_flow'] = (top['price'] / top['cash_flow_per_share']).round(2)

  return top[[column for column in CFPS_COLUMNS if column in top.columns]]


def build_summary_email(tickers_processed: int, results_count: int,
                        filtered_df: Optional[pd.DataFrame], timestamp: str,
                        results_df: Optional[pd.DataFrame] = None) -> EmailMessage:
  """Build the scrape complete email.

  Args:
      tickers_processed: how many tickers the run attempted
      results_count: how many tickers returned metrics
      filtered_df: the stocks that passed the screen, or None if there were no results
      timestamp: the run timestamp used in the result file names
      results_df: every stock that returned metrics (unfiltered), used for the top CFPS section

  Returns:
      An EmailMessage without sender/recipient set.
  """
  passed = 0 if filtered_df is None else len(filtered_df)
  undervalued_df = None
  if filtered_df is not None and 'undervalued' in filtered_df.columns:
    undervalued_df = filtered_df[filtered_df['undervalued'].eq(True)]
  undervalued = 0 if undervalued_df is None else len(undervalued_df)
  safest_df = get_safest_undervalued(undervalued_df) if undervalued else None

  lines = [
    f"Stock scrape {timestamp} is complete.",
    "",
    f"Tickers processed: {tickers_processed}",
    f"Tickers with metrics: {results_count}",
    f"Passed quality screen: {passed}",
    f"Undervalued (margin of safety target met): {undervalued}",
    "",
  ]

  if results_count == 0:
    lines.append("No results were returned. Check getrich.log, this is often caused by rate limiting.")
  elif undervalued and safest_df.empty:
    lines.append(f"None of the undervalued stocks reached the minimum safety score of {MIN_SAFETY_SCORE}.")
  elif undervalued:
    columns = [column for column in SUMMARY_COLUMNS if column in safest_df.columns]
    lines.append(f"The {len(safest_df)} safest undervalued stocks (safety score {MIN_SAFETY_SCORE}+), most undervalued first.")
    lines.append("Safety ranks balance sheet, returns, country risk and how much growth the price assumes.")
    lines.append("")
    lines.append(safest_df[columns].to_string(index=False))
    lines.append("")
    lines += build_safest_buys_analysis(safest_df)
  elif passed:
    lines.append("No stocks passing the screen met the margin of safety target.")

  top_cfps = get_top_cash_flow_per_share(results_df)
  if top_cfps is not None:
    if lines[-1]:
      lines.append("")
    lines += [f"Top {len(top_cfps)} by cash flow per share (all stocks scraped, TTM operating cash flow / share):"]
    lines.append(top_cfps.to_string(index=False))

  lines += ["", f"Results are saved under results/ with timestamp {timestamp}."]

  message = EmailMessage()
  message['Subject'] = f"Stock scrape complete: {passed} passed, {undervalued} undervalued"
  message.set_content("\n".join(lines))
  return message


def build_failure_email(error_traceback: str, timestamp: str) -> EmailMessage:
  """Build the scrape failed email.

  Args:
      error_traceback: the formatted traceback of the crash
      timestamp: when the failure happened

  Returns:
      An EmailMessage without sender/recipient set.
  """
  error_line = error_traceback.strip().splitlines()[-1]

  lines = [
    f"Stock scrape failed at {timestamp}.",
    "",
    f"Error: {error_line}",
    "",
    "Results saved before the crash are in stock_analysis_backup.parquet (saved after every batch).",
    "See getrich.log for details.",
    "",
    "Traceback:",
    error_traceback,
  ]

  message = EmailMessage()
  message['Subject'] = f"Stock scrape FAILED: {error_line[:100]}"
  message.set_content("\n".join(lines))
  return message


def send_email(message: EmailMessage, attachment_path: Optional[str] = None) -> bool:
  """Send an email through Gmail, optionally attaching a PDF.

  Never raises, so a mail problem can't crash the end of a long scrape.

  Args:
      message: the email to send
      attachment_path: optional path of a PDF to attach

  Returns:
      True if the email was sent, False otherwise.
  """
  sender = os.environ.get('GMAIL_ADDRESS')
  password = os.environ.get('GMAIL_APP_PASSWORD')

  if not sender or not password:
    logger.warning("GMAIL_ADDRESS or GMAIL_APP_PASSWORD not set, skipping email notification")
    print("GMAIL_ADDRESS or GMAIL_APP_PASSWORD not set, skipping email notification")
    return False

  message['From'] = sender
  # without a separate recipient the summary goes to the sending account itself
  message['To'] = os.environ.get('NOTIFY_EMAIL') or sender

  if attachment_path and os.path.exists(attachment_path):
    with open(attachment_path, 'rb') as attachment:
      message.add_attachment(attachment.read(), maintype='application', subtype='pdf',
                             filename=os.path.basename(attachment_path))

  try:
    with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=30) as server:
      server.starttls()
      server.login(sender, password)
      server.send_message(message)
  except (smtplib.SMTPException, OSError) as e:
    logger.error(f"Error sending email notification: {str(e)}")
    print(f"Error sending email notification: {str(e)}")
    return False

  logger.info(f"Email notification sent to {message['To']}")
  print(f"Email notification sent to {message['To']}")
  return True
