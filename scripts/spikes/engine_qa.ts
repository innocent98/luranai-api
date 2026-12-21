/**
 * Runs luran-sites' QA worker (the one the publish gate uses: 390px overflow pass, contrast, tap targets, links,
 * CSP, unfilled slots) over the bundles the engine wrote, served the way the renderer serves them.
 * Reads <dir>/<job>/bundle.json, writes <dir>/<job>/qa.json and prints one line per job. No network:
 * fonts and images are answered locally. Run from the luran-sites checkout (it needs its node_modules and a Chromium):
 *
 *   cd ../luran-sites && LURAN_SITES=$PWD npx tsx /path/to/luran/scripts/spikes/engine_qa.ts <evidence dir> [job-regex]
 */
import { existsSync, readdirSync, writeFileSync } from "node:fs";
import path from "node:path";

async function main() {
  const root = process.env.LURAN_SITES ?? process.cwd();
  const dir = path.resolve(process.argv[2] ?? "");
  const only = process.argv[3] ? new RegExp(process.argv[3]) : null;
  const { launchBrowser } = await import(path.join(root, "src/qa/browser"));
  const { runQa } = await import(path.join(root, "src/qa/runner"));
  const { redactSecrets } = await import(path.join(root, "src/qa/preview-session"));
  const { loadBundleFixture, mockExternalHosts, serveBundleSite } = await import(path.join(root, "src/qa/seed/bundle-site"));
  const browser = await launchBrowser();
  try {
    for (const job of readdirSync(dir).sort()) {
      const file = path.join(dir, job, "bundle.json");
      if (!existsSync(file) || (only && !only.test(job))) continue;
      const fixture = loadBundleFixture(file);
      const bound = /law/.test(job) ? "law-firm" : /restaurant/.test(job) ? "restaurant" : /portfolio/.test(job) ? "portfolio-developer" : "store-fashion";
      const site = await serveBundleSite({ published: fixture.bundle, name: `eng-${job}`.slice(0, 40), bound });
      try {
        const report = await runQa({ baseUrl: site.origin, id: `engine-${job}`, browser, prepare: mockExternalHosts, maxPages: 6 });
        writeFileSync(path.join(dir, job, "qa.json"), redactSecrets(JSON.stringify(report, null, 2)) + "\n");
        const codes = [...new Set(report.findings.map((f: { severity: string; code: string }) => `${f.severity[0]}:${f.code}`))].sort();
        console.log(`${job.padEnd(28)} blocked=${report.blocked} errors=${report.summary.errors} warnings=${report.summary.warnings} info=${report.summary.info}  ${codes.join(" ")}`);
      } finally {
        await site.close();
      }
    }
  } finally {
    await browser.close();
  }
}
main().catch((e) => {
  console.error(e);
  process.exit(2);
});
