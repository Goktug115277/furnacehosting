export async function POST(request: Request) {
  try {
    const secret = String(process.env.RECAPTCHA_SECRET_KEY || "").trim();
    if (!secret) {
      console.error("verify-recaptcha missing RECAPTCHA_SECRET_KEY");
      return Response.json({ ok: false, error: "not_configured" }, { status: 503 });
    }

    let token = "";
    try {
      const body = await request.json();
      token = String(body?.token || "").trim();
    } catch {
      return Response.json({ ok: false, error: "invalid_json" }, { status: 400 });
    }

    if (!token || token.length > 4096) {
      return Response.json({ ok: false, error: "missing_token" }, { status: 400 });
    }

    const forwarded = request.headers.get("x-forwarded-for") || "";
    const remoteIp = forwarded.split(",")[0]?.trim() || "";

    const params = new URLSearchParams();
    params.set("secret", secret);
    params.set("response", token);
    if (remoteIp) {
      params.set("remoteip", remoteIp);
    }

    const verifyRes = await fetch("https://www.google.com/recaptcha/api/siteverify", {
      method: "POST",
      headers: {
        "Content-Type": "application/x-www-form-urlencoded"
      },
      body: params.toString()
    });

    if (!verifyRes.ok) {
      console.error("verify-recaptcha upstream error", verifyRes.status);
      return Response.json({ ok: false, error: "upstream_failed" }, { status: 502 });
    }

    const data = await verifyRes.json();
    if (!data || data.success !== true) {
      const codes = Array.isArray(data?.["error-codes"]) ? data["error-codes"] : [];
      console.error("verify-recaptcha rejected", codes);
      return Response.json({ ok: false, error: "captcha_failed", codes }, { status: 400 });
    }

    const host = String(data.hostname || "").toLowerCase();
    const allowed =
      !host ||
      host === "furnacehosting.com" ||
      host === "www.furnacehosting.com" ||
      host === "localhost" ||
      host === "127.0.0.1" ||
      host.endsWith(".vercel.app");

    if (!allowed) {
      console.error("verify-recaptcha hostname mismatch", host);
      return Response.json({ ok: false, error: "invalid_hostname" }, { status: 400 });
    }

    return Response.json(
      { ok: true },
      {
        status: 200,
        headers: {
          "Cache-Control": "no-store"
        }
      }
    );
  } catch (err) {
    console.error("verify-recaptcha unexpected error", err);
    return Response.json({ ok: false, error: "server_error" }, { status: 500 });
  }
}
