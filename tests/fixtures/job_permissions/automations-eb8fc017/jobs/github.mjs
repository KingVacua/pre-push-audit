// Small excerpt from KingVacua/automations jobs/github.mjs at 3808e6d.
// readRepo GETs /issues and /pulls. readKnown GETs /issues. saveKnown PATCHes
// and POSTs /issues.
const base = `/repos/${"KingVacua/automations"}`;

async function request(path, options = {}) {
  return fetch(`https://api.github.com${path}`, options);
}

export async function readKnown() {
  return request(`${base}/issues?state=all&per_page=100`);
}

export async function saveKnown(number) {
  await request(`${base}/issues/${number}`, { method: "PATCH" });
  await request(`${base}/issues`, { method: "POST" });
}

export async function readRepo(repo, since) {
  const base = `/repos/${repo.full}`;
  const [issues, pulls] = await Promise.all([
    request(`${base}/issues?state=open&per_page=100`),
    request(`${base}/pulls?state=open&per_page=100`),
  ]);
  return { issues, pulls, since };
}
