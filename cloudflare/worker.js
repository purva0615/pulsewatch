// Deploy on Workers Free. Set PW_URL and secret PW_CRON_TOKEN in dashboard.
// Cron: 0 * * * * (monitor), 10 * * * * (AI), 20 0 * * * (retention).
export default { async scheduled(event, env, ctx) {
  const kind = { '0 * * * *':'monitor', '10 * * * *':'ai', '20 0 * * *':'retention' }[event.cron];
  if (!kind || !/^https:\/\/[a-z0-9-]+\.onrender\.com$/.test(env.PW_URL) || !env.PW_CRON_TOKEN) throw Error('Invalid cron configuration');
  const r = await fetch(`${env.PW_URL}/internal/batch/${kind}`, {method:'POST', headers:{Authorization:`Bearer ${env.PW_CRON_TOKEN}`},redirect:'manual'});
  console.log(kind, r.status); // Never log body or secrets.
  if (!r.ok) throw Error(`Batch failed: ${r.status}`);
}};
