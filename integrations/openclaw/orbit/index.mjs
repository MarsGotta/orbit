import { Hub } from "./hub.mjs";
import { Mailbox } from "./mailbox.mjs";
import { registerTools } from "./tools.mjs";

const name = "Orbit";
const description = "Orbit agents-v1 channel";

export default {
  id: "orbit",
  name,
  description,
  register(api) {
    const live = new Map();
    if (api.registrationMode === "full" || api.registrationMode === "tool-discovery") {
      registerTools(api, live);
    }
    if (api.registrationMode === "tool-discovery") return;
    api.registerChannel({
      plugin: {
        id: "orbit",
        meta: { id: "orbit", label: name, selectionLabel: name, docsPath: "/channels", blurb: description },
        capabilities: { chatTypes: ["direct"] },
        config: {
          listAccountIds: () => ["default"],
          resolveAccount: (cfg) => ({ enabled: cfg.channels?.orbit?.enabled === true }),
          isEnabled: ({ enabled }) => enabled,
          isConfigured: () => Boolean(process.env.ORBIT_HUB_URL && process.env.ORBIT_AGENT_TOKEN),
        },
        gateway: {
          startAccount(ctx) {
            const hub = new Hub(process.env.ORBIT_HUB_URL, process.env.ORBIT_AGENT_TOKEN);
            return new Mailbox(hub, api.runtime, ctx, live).run();
          },
        },
      },
    });
  },
};
