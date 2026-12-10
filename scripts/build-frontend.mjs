import { cp, mkdir, writeFile } from "node:fs/promises";
import { resolve } from "node:path";

const configuredApiUrl = process.env.CINESEAT_API_URL?.trim();
if (!configuredApiUrl) {
  throw new Error("Set CINESEAT_API_URL to the deployed HTTPS backend origin.");
}

let apiOrigin;
try {
  const apiUrl = new URL(configuredApiUrl);
  if (
    apiUrl.protocol !== "https:"
    || apiUrl.username
    || apiUrl.password
    || (apiUrl.pathname !== "/" && apiUrl.pathname !== "")
    || apiUrl.search
    || apiUrl.hash
  ) {
    throw new Error();
  }
  apiOrigin = apiUrl.origin;
} catch {
  throw new Error("CINESEAT_API_URL must be an HTTPS origin without a path or credentials.");
}

const frontendDirectory = resolve("frontend");
const outputDirectory = resolve("dist");
await mkdir(outputDirectory, { recursive: true });
await cp(frontendDirectory, outputDirectory, { recursive: true });
await writeFile(
  resolve(outputDirectory, "config.js"),
  `"use strict";\n\nwindow.CINESEAT_API_URL = ${JSON.stringify(apiOrigin)};\n`,
  "utf8",
);

console.log(`Built static frontend for ${apiOrigin}`);
