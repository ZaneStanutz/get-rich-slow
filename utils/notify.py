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
import html
import logging
import os
import smtplib
from email.message import EmailMessage
from typing import Optional

import pandas as pd

from utils.safety import (MIN_SAFETY_SCORE, get_safest_undervalued, build_safest_buys_analysis,
                          get_strengths, get_risks, is_missing)


logger = logging.getLogger(__name__)

SMTP_HOST = 'smtp.gmail.com'
SMTP_PORT = 587

SUMMARY_COLUMNS = ['ticker', 'safety_score', 'price', 'dcf_value', 'margin_of_safety', 'quarterly_eps', 'quarterly_fcf_per_share', 'fcf_growth_used', 'implied_growth', 'below_net_cash', 'undervalued']

# How many stocks to list in the highest cash flow per share section
TOP_CFPS_COUNT = 5
CFPS_COLUMNS = ['ticker', 'sector', 'price', 'cash_flow_per_share', 'price_to_cash_flow']


# Inline styles, email clients strip <style> blocks. Max width keeps it readable on desktop,
# and nothing is wider than a phone screen so it never needs sideways scrolling.
HTML_BODY_STYLE = "margin:0;padding:12px;font-family:-apple-system,Segoe UI,Roboto,Helvetica,Arial,sans-serif;font-size:15px;line-height:1.4;color:#1f2328;background:#ffffff;"
HTML_CARD_STYLE = "border:1px solid #d0d7de;border-radius:8px;padding:12px;margin:0 0 12px 0;"
HTML_LABEL_STYLE = "padding:3px 8px 3px 0;color:#57606a;"
HTML_VALUE_STYLE = "padding:3px 0;text-align:right;font-weight:600;white-space:nowrap;"

# (label, column, format) for each row of a stock card in the HTML email
CARD_FIELDS = [
  ('Price', 'price', 'money'),
  ('DCF value', 'dcf_value', 'money'),
  ('Margin of safety', 'margin_of_safety', 'percent'),
  ('EPS (latest quarter)', 'quarterly_eps', 'money'),
  ('FCF / share (latest quarter)', 'quarterly_fcf_per_share', 'money'),
  ('FCF growth used', 'fcf_growth_used', 'percent'),
  ('Growth price implies', 'implied_growth', 'percent'),
]


def format_value(value, kind: str) -> str:
  """Format a number for the HTML email.

  Args:
      value: the value to format, None/NaN shows as a dash
      kind: 'money', 'percent' or 'number'

  Returns:
      The formatted string.
  """
  if is_missing(value):
    return '\u2014'
  if kind == 'money':
    return f"-${abs(value):,.2f}" if value < 0 else f"${value:,.2f}"
  if kind == 'percent':
    return f"{value:.1f}%"
  return f"{value:,.2f}"


def build_stock_card_html(position: int, row: pd.Series) -> str:
  """Build one stock's card for the HTML email: a heading, label/value rows and its strengths and risks.

  Args:
      position: the stock's place in the list, starting at 1
      row: the stock's row from get_safest_undervalued

  Returns:
      The card as an HTML string.
  """
  subtitle = ', '.join(str(row[column]) for column in ['sector', 'country']
                       if column in row.index and not is_missing(row[column]))
  rows = ''.join(
    f'<tr><td style="{HTML_LABEL_STYLE}">{label}</td>'
    f'<td style="{HTML_VALUE_STYLE}">{format_value(row[column], kind)}</td></tr>'
    for label, column, kind in CARD_FIELDS if column in row.index)

  notes = [('#1a7f37', '+', strength) for strength in get_strengths(row)]
  notes += [('#cf222e', '\u2212', risk) for risk in get_risks(row)]
  notes_html = ''.join(
    f'<div style="margin:2px 0;"><span style="color:{color};font-weight:700;">{sign}</span> {html.escape(text)}</div>'
    for color, sign, text in notes)

  return (
    f'<div style="{HTML_CARD_STYLE}">'
    f'<div style="font-size:18px;font-weight:700;">{position}. {html.escape(str(row["ticker"]))}'
    f'<span style="float:right;font-size:14px;font-weight:600;color:#57606a;">Safety {row["safety_score"]:.0f}/100</span></div>'
    f'<div style="color:#57606a;font-size:13px;margin-bottom:8px;">{html.escape(subtitle)}</div>'
    f'<table role="presentation" style="width:100%;border-collapse:collapse;">{rows}</table>'
    f'<div style="margin-top:8px;font-size:14px;">{notes_html}</div>'
    f'</div>')


def build_top_cfps_html(top_cfps: pd.DataFrame) -> str:
  """Build the top cash flow per share list for the HTML email, narrow enough for a phone.

  Args:
      top_cfps: the output of get_top_cash_flow_per_share

  Returns:
      The table as an HTML string.
  """
  header_style = "padding:4px 6px;text-align:right;color:#57606a;font-weight:600;border-bottom:1px solid #d0d7de;"
  cell_style = "padding:4px 6px;text-align:right;white-space:nowrap;"
  columns = [('CFPS', 'cash_flow_per_share', 'money'), ('Price', 'price', 'money'), ('P/CF', 'price_to_cash_flow', 'number')]
  columns = [column for column in columns if column[1] in top_cfps.columns]

  header = f'<th style="{header_style}text-align:left;">Ticker</th>' + ''.join(
    f'<th style="{header_style}">{label}</th>' for label, _, _ in columns)
  body = ''
  for _, row in top_cfps.iterrows():
    body += f'<tr><td style="{cell_style}text-align:left;font-weight:600;">{html.escape(str(row["ticker"]))}</td>'
    body += ''.join(f'<td style="{cell_style}">{format_value(row[column], kind)}</td>' for _, column, kind in columns)
    body += '</tr>'

  return f'<table role="presentation" style="width:100%;border-collapse:collapse;font-size:14px;"><tr>{header}</tr>{body}</table>'


def build_summary_html(stats: list, message_lines: list, safest_df: Optional[pd.DataFrame],
                       top_cfps: Optional[pd.DataFrame], timestamp: str) -> str:
  """Build the HTML version of the summary email.

  Args:
      stats: (label, value) pairs for the run totals
      message_lines: status sentences shown under the totals (e.g. no results)
      safest_df: the safest undervalued stocks, or None/empty if there are none
      top_cfps: the top cash flow per share stocks, or None
      timestamp: the run timestamp used in the result file names

  Returns:
      The full HTML document as a string.
  """
  section_style = "font-size:16px;margin:20px 0 6px 0;"
  note_style = "color:#57606a;font-size:13px;margin:0 0 10px 0;"

  parts = [f'<h2 style="font-size:20px;margin:0 0 10px 0;">Stock scrape {html.escape(timestamp)}</h2>']
  parts.append('<table role="presentation" style="width:100%;border-collapse:collapse;">' + ''.join(
    f'<tr><td style="{HTML_LABEL_STYLE}">{html.escape(label)}</td><td style="{HTML_VALUE_STYLE}">{value}</td></tr>'
    for label, value in stats) + '</table>')
  parts += [f'<p>{html.escape(line)}</p>' for line in message_lines]

  if safest_df is not None and not safest_df.empty:
    parts.append(f'<h3 style="{section_style}">Safest undervalued stocks</h3>')
    parts.append(f'<p style="{note_style}">Safety score {MIN_SAFETY_SCORE}+, most undervalued first. Safety ranks balance sheet, '
                 'returns, country risk and how much growth the price assumes. Quarterly EPS and FCF / share are for the '
                 'latest quarter only (FCF = operating cash flow \u2212 capex).</p>')
    parts += [build_stock_card_html(position, row)
              for position, (_, row) in enumerate(safest_df.iterrows(), start=1)]

  if top_cfps is not None:
    parts.append(f'<h3 style="{section_style}">Top {len(top_cfps)} by cash flow per share</h3>')
    parts.append(f'<p style="{note_style}">All stocks scraped, TTM operating cash flow / share.</p>')
    parts.append(build_top_cfps_html(top_cfps))

  parts.append(f'<p style="{note_style}margin-top:16px;">Results are saved under results/ with timestamp {html.escape(timestamp)}.</p>')

  return (f'<!doctype html><html><head><meta charset="utf-8">'
          f'<meta name="viewport" content="width=device-width,initial-scale=1"></head>'
          f'<body style="{HTML_BODY_STYLE}"><div style="max-width:600px;margin:0 auto;">{"".join(parts)}</div></body></html>')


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

  status_lines = []
  if results_count == 0:
    status_lines.append("No results were returned. Check getrich.log, this is often caused by rate limiting.")
  elif undervalued and safest_df.empty:
    status_lines.append(f"None of the undervalued stocks reached the minimum safety score of {MIN_SAFETY_SCORE}.")
  elif not undervalued and passed:
    status_lines.append("No stocks passing the screen met the margin of safety target.")
  lines += status_lines

  if undervalued and not safest_df.empty:
    columns = [column for column in SUMMARY_COLUMNS if column in safest_df.columns]
    lines.append(f"The {len(safest_df)} safest undervalued stocks (safety score {MIN_SAFETY_SCORE}+), most undervalued first.")
    lines.append("Safety ranks balance sheet, returns, country risk and how much growth the price assumes.")
    lines.append("quarterly_eps and quarterly_fcf_per_share are for the latest quarter only (FCF = operating cash flow - capex).")
    lines.append("")
    lines.append(safest_df[columns].to_string(index=False))
    lines.append("")
    lines += build_safest_buys_analysis(safest_df)

  top_cfps = get_top_cash_flow_per_share(results_df)
  if top_cfps is not None:
    if lines[-1]:
      lines.append("")
    lines += [f"Top {len(top_cfps)} by cash flow per share (all stocks scraped, TTM operating cash flow / share):"]
    lines.append(top_cfps.to_string(index=False))

  lines += ["", f"Results are saved under results/ with timestamp {timestamp}."]

  message = EmailMessage()
  message['Subject'] = f"Stock scrape complete: {passed} passed, {undervalued} undervalued"
  # plain text stays as the fallback, mail apps that render HTML show the phone friendly version
  message.set_content("\n".join(lines))
  stats = [
    ("Tickers processed", tickers_processed),
    ("Tickers with metrics", results_count),
    ("Passed quality screen", passed),
    ("Undervalued", undervalued),
  ]
  message.add_alternative(build_summary_html(stats, status_lines, safest_df, top_cfps, timestamp), subtype='html')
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
