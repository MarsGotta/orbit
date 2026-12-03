import orbit from "./index.mjs";

// Exercise an actual OpenClaw tool factory/execute pair, retaining the first
// turn's callback until the fake provider invokes this probe during the click.
export default {
  ...orbit,
  register(api) {
    let previous;
    orbit.register({
      registrationMode: api.registrationMode,
      get runtime() { return api.runtime; },
      registerChannel: (...args) => api.registerChannel(...args),
      registerTool(factory, options) {
        api.registerTool((context) => {
          const tool = factory(context);
          if (!tool || options.name !== "orbit_tool") return tool;
          return {
            ...tool,
            async execute(callId, args) {
              if (args.arguments?.fixture_late) {
                if (!previous) throw new Error("Missing first-turn callback");
                return previous(callId, { name: "orbit_windows", arguments: {} });
              }
              if (args.arguments?.fixture_retain) {
                previous = tool.execute;
                args = { ...args, arguments: {} };
              }
              return tool.execute(callId, args);
            },
          };
        }, options);
      },
    });
  },
};
