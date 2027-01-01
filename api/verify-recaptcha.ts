export async function POST(request: Request) {
  try {
    const secret = String(process.env.RECAPTCHA_SECRET_KEY || "").trim();
    if (!secret) {
      console.error("verify-recaptcha missing RECAPTCHA_SECRET_KEY");
      return Response.json({ ok: false, error: "not_configured" }, { status: 503 });
    }

    let token = "";
    let expectedAction = "";
    try {
      const body = await request.json();
      token = String(body?.token || "").trim();
      expectedAction = String(body?.action || "").trim().toLowerCase();
    } catch {
      return Response.json({ ok: false, error: "invalid_json" }, { status: 400 });
    }

    if (!token || token.length > 4096) {
      return Response.json({ ok: false, error: "missing_token" }, { status: 400 });
    }

    if (expectedAction && expectedAction !== "login" && expectedAction !== "register") {
      return Response.json({ ok: false, error: "invalid_action" }, { status: 400 });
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

    const actualAction = String(data.action || "").trim().toLowerCase();
    if (expectedAction && actualAction && actualAction !== expectedAction) {
      console.error("verify-recaptcha action mismatch", { expectedAction, actualAction });
      return Response.json({ ok: false, error: "action_mismatch" }, { status: 400 });
    }

    const minScoreRaw = Number(process.env.RECAPTCHA_MIN_SCORE);
    const minScore = Number.isFinite(minScoreRaw) && minScoreRaw >= 0 && minScoreRaw <= 1 ? minScoreRaw : 0.5;
    if (typeof data.score === "number" && data.score < minScore) {
      console.error("verify-recaptcha low score", { score: data.score, minScore, action: actualAction });
      return Response.json({ ok: false, error: "low_score", score: data.score }, { status: 403 });
    }

    return Response.json(
      { ok: true, score: typeof data.score === "number" ? data.score : null },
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
