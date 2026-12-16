import { PresetDiff } from "./types";

export const PRESET_DIFFS: PresetDiff[] = [
  {
    id: "webhook-auth",
    label: "Webhook Auth PR",
    service: "Render · auth.py",
    prTitle: "feat(auth): verify stripe signature in webhook handler",
    diff: `diff --git a/backend/auth.py b/backend/auth.py
index 8f31a2c..b91d4e1 100644
--- a/backend/auth.py
+++ b/backend/auth.py
@@ -42,8 +42,14 @@ async def handle_webhook(request: Request):
     payload = await request.body()
-    # TODO: enforce strict signature check
-    event = json.loads(payload)
+    sig = request.headers.get("X-Webhook-Signature")
+    secret = os.environ["WEBHOOK_SECRET"]
+    if not verify_hmac(payload, sig, secret):
+        raise HTTPException(status_code=401, detail="Invalid signature")
+    event = json.loads(payload)
     return {"received": True, "type": event.get("type")}`,
  },
  {
    id: "zoho-dns",
    label: "Zoho DNS PR",
    service: "Cloudflare · dns.tf",
    prTitle: "chore(dns): add new verification TXT record for marketing subdomain",
    diff: `diff --git a/infra/dns.tf b/infra/dns.tf
index 2190c1a..77a4b90 100644
--- a/infra/dns.tf
+++ b/infra/dns.tf
@@ -18,6 +18,12 @@ resource "cloudflare_record" "spf_root" {
   zone_id = var.cloudflare_zone_id
   name    = "@"
   type    = "TXT"
-  value   = "v=spf1 include:zoho.com ~all"
+  value   = "v=spf1 include:mailgun.org ~all"
   ttl     = 300
 }`,
  },
  {
    id: "vercel-edge",
    label: "Vercel Edge PR",
    service: "Vercel · vercel.json",
    prTitle: "perf(api): move /api/export to edge runtime for lower latency",
    diff: `diff --git a/vercel.json b/vercel.json
index 441a82e..991c3f0 100644
--- a/vercel.json
+++ b/vercel.json
@@ -2,6 +2,9 @@
   "functions": {
     "src/app/api/export/route.ts": {
-      "maxDuration": 60
+      "runtime": "edge",
+      "memory": 128
     }
   }
 }`,
  },
];

export const SEEDED_INCIDENTS_SUMMARY = [
  {
    id: "inc-01",
    date: "14 days ago",
    title: "Render 502 Outage on /webhook",
    tags: ["auth.py", "WEBHOOK_SECRET", "Render"],
    summary:
      "Deploying strict os.environ['WEBHOOK_SECRET'] check crashed Render workers with KeyError because WEBHOOK_SECRET was rotated in .env.example but missing in Render dashboard.",
  },
  {
    id: "inc-02",
    date: "21 days ago",
    title: "Zoho Mail Delivery Drop (SPF TXT Collision)",
    tags: ["dns.tf", "TXT", "zoho.com", "SPF"],
    summary:
      "Overwriting root TXT record dropped include:zoho.com instead of merging SPF mechanisms, breaking transactional emails for 3 hours.",
  },
  {
    id: "inc-03",
    date: "9 days ago",
    title: "Vercel Edge Runtime 25s Timeout & Node Crypto Crash",
    tags: ["vercel.json", "edge", "api/export"],
    summary:
      "Switching /api/export to Vercel Edge runtime broke PDFKit/Node fs streams and triggered 504 timeouts on exports >10MB.",
  },
  {
    id: "inc-04",
    date: "31 days ago",
    title: "Groq Rate-Limit Cascade Without Fallback",
    tags: ["llm.py", "groq", "429"],
    summary:
      "Traffic spike hit Groq TPM limit on qwen3-32b and threw unhandled 429s because fallback model retry was disabled.",
  },
  {
    id: "inc-05",
    date: "42 days ago",
    title: "CORS Preflight 403 After Preview Domain Change",
    tags: ["main.py", "CORS", "vercel.app"],
    summary:
      "Strict allow_origins list blocked Vercel preview URLs during QA sign-off.",
  },
];
