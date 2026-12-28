(async () => {
  if (!/(^|\.)strava\.com$/.test(location.hostname)) { alert("Open strava.com (signed in) and click this bookmark again."); return; }
  const all = confirm("Pull your whole Strava history?\n\nOK = everything (slow, for a first import)\nCancel = your latest 30 activities");
  const H = { headers: { "X-Requested-With": "XMLHttpRequest", Accept: "application/json" } };
  const keep = ["id", "name", "sport_type", "start_time", "distance_raw", "moving_time_raw", "elapsed_time_raw", "elevation_gain_raw", "trainer", "commute", "has_latlng"];
  let acts = [];
  for (let p = 1; ; p++) {
    const r = await fetch("/athlete/training_activities?page=" + p, H);
    if (!r.ok) { alert("Strava answered " + r.status + ". Are you signed in?"); return; }
    const j = await r.json();
    acts.push(...j.models.map((m) => Object.fromEntries(keep.map((k) => [k, m[k]]))));
    if (!j.models.length || acts.length >= j.total || (!all && acts.length >= 30)) break;
  }
  if (!all) acts = acts.slice(0, 30);
  const gpx = {}, title = document.title, withGps = acts.filter((a) => a.has_latlng);
  for (const [i, a] of withGps.entries()) {
    document.title = `Routes ${i + 1}/${withGps.length}`;
    const r = await fetch("/activities/" + a.id + "/export_gpx");
    if (r.ok) { const t = await r.text(); if (t.includes("<gpx")) gpx[a.id] = t; }
    await new Promise((s) => setTimeout(s, all ? 1500 : 250));
  }
  document.title = title;
  const day = new Date().toISOString().slice(0, 10);
  const blob = new Blob([JSON.stringify({ kind: "strava-pull", pulled: new Date().toISOString(), activities: acts, gpx })], { type: "application/json" });
  const link = Object.assign(document.createElement("a"), { href: URL.createObjectURL(blob), download: `strava-pull-${day}.json` });
  document.body.append(link); link.click(); link.remove();
  alert(`Saved ${acts.length} activities (${Object.keys(gpx).length} routes) to Downloads as strava-pull-${day}.json.\n\nThen run: python3 scripts/update.py`);
})();
