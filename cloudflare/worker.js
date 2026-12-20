function validateConfig(env) {
  if (!/^https:\/\/[a-z0-9-]+\.onrender\.com$/.test(env.PW_URL || "")) {
    throw Error("Invalid PW_URL binding");
  }

  if (!env.PW_CRON_TOKEN || env.PW_CRON_TOKEN.length < 32) {
    throw Error("Missing or invalid PW_CRON_TOKEN binding");
  }
}

export default {
  async fetch(request, env) {
    if (request.method !== "GET" || new URL(request.url).pathname !== "/health") {
      return new Response("Not found", { status: 404 });
    }

    try {
      validateConfig(env);
      return new Response("Scheduler ready", { status: 200 });
    } catch (e) {
      console.error(e.message);
      return new Response("Scheduler not ready", { status: 503 });
    }
  },

  async scheduled(event, env, ctx) {
    validateConfig(env);

    const kind = {
      "0 * * * *": "monitor",
      "10 * * * *": "ai",
      "20 0 * * *": "retention"
    }[event.cron];

    if (!kind) {
      throw Error("Unrecognized cron expression");
    }

    const r = await fetch(`${env.PW_URL}/internal/batch/${kind}`, {
      method: "POST",
      headers: {
        Authorization: `Bearer ${env.PW_CRON_TOKEN}`
      },
      redirect: "manual"
    });

    console.log(kind, r.status);

    if (!r.ok) {
      throw Error(`Batch failed: ${r.status}`);
    }
  }
};