// Small excerpt from KingVacua/automations jobs/scheduled-job.mjs at 3808e6d.
// runDigest -> scan -> d.readRepo. runCheck -> d.readKnown / d.saveKnown.
import { readKnown, readRepo, saveKnown } from "./github.mjs";

async function scan(since, d) {
  const rows = [];
  for (const repo of [{ full: "KingVacua/pre-push-audit" }]) {
    rows.push(await d.readRepo(repo, since));
  }
  return rows;
}

async function runCheck(d) {
  const known = await d.readKnown();
  await d.saveKnown(known.number, []);
}

async function runDigest(d) {
  const rows = await scan(new Date(0).toISOString(), d);
  return rows;
}

const tasks = {
  check: runCheck,
  digest: runDigest,
};

export async function runTask(name = "check") {
  const d = { readKnown, readRepo, saveKnown };
  return tasks[name](d);
}
