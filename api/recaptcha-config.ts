export async function GET() {
  try {
    const siteKey = String(process.env.RECAPTCHA_SITE_KEY || "").trim();
    const secretConfigured = Boolean(String(process.env.RECAPTCHA_SECRET_KEY || "").trim());
    return Response.json(
      {
        ok: true,
        enabled: Boolean(siteKey && secretConfigured),
        siteKey: siteKey && secretConfigured ? siteKey : ""
      },
      {
        status: 200,
        headers: {
          "Cache-Control": "no-store"
        }
      }
    );
  } catch (err) {
    console.error("recaptcha-config error", err);
    return Response.json({ ok: false, enabled: false, siteKey: "" }, { status: 500 });
  }
}
