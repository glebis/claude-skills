// Preloaded into announce_publication.ts by case_layout_announce_refuses_resend.
// Answers the curriculum feed from EVAL_FEED_STATUS and blocks every other request.
import http from "node:http";
import https from "node:https";
import { syncBuiltinESMExports } from "node:module";

const blocked = (what) => { throw new Error(`eval blocked a network request: ${what}`); };

globalThis.fetch = async (input) => {
  const url = String(input?.url ?? input);
  if (!url.includes("/api/curriculum/")) blocked(url);
  return Response.json({ meetings: [{ number: "02", publication_status: process.env.EVAL_FEED_STATUS ?? "draft" }] });
};
for (const mod of [http, https]) {
  mod.request = () => blocked("http(s).request");
  mod.get = () => blocked("http(s).get");
}
syncBuiltinESMExports();
