# La Canasta: sends one hand-written monthly email (notas/newsletter-YYYY-MM.html) to the subscriber list in Brevo.
# Used for November 2026 (Ramon approved the one-page report as the subscriber email, 30 Nov 2026).
# Marks the month in index/informes/enviados.txt so send_report_email.py never sends a second email for it.
import json, os, sys, requests
m = sys.argv[1]
subject = sys.argv[2]
attachment = sys.argv[3].strip() if len(sys.argv) > 3 else ""  # optional: absolute URL of a PDF to attach (added 1 Jan 2027)
preview = sys.argv[4].strip() if len(sys.argv) > 4 and sys.argv[4].strip() else "En noviembre, los precios del súper bajaron 0,5%."
sent = open("index/informes/enviados.txt", encoding="utf-8").read().split() if os.path.exists("index/informes/enviados.txt") else []
if m in sent:
    sys.exit(f"{m} was already sent. Not sending again.")
key, list_id, sender = (os.environ[k].strip() for k in ("BREVO_API_KEY", "BREVO_LIST_ID", "BREVO_SENDER"))
h = {"api-key": key, "accept": "application/json", "content-type": "application/json"}
body = {"name": f"Informe {m}", "subject": subject, "previewText": preview,
        "sender": {"name": "La Canasta", "email": sender}, "replyTo": "hola@lacanastaindex.com",
        "htmlContent": open(f"notas/newsletter-{m}.html", encoding="utf-8").read(), "recipients": {"listIds": [int(list_id)]}}
if attachment:
    body["attachmentUrl"] = attachment
r = requests.post("https://api.brevo.com/v3/emailCampaigns", headers=h, json=body, timeout=60)
if r.status_code not in (200, 201):
    sys.exit(f"Brevo did not create the campaign ({r.status_code}): {r.text[:300]}")
cid = r.json()["id"]
s = requests.post(f"https://api.brevo.com/v3/emailCampaigns/{cid}/sendNow", headers=h, timeout=60)
if s.status_code not in (200, 202, 204):
    sys.exit(f"Campaign {cid} created but not sent ({s.status_code}): {s.text[:300]}")
with open("index/informes/enviados.txt", "a", encoding="utf-8") as f:
    f.write(m + "\n")
print(f"Sent: campaign {cid} ({m}) to list {list_id}.")
