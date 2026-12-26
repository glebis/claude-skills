// Loaded by the `pi` agent only (see agents.json). Pi lists Ollama's DeepSeek as a
// model without thinking and then drops the effort level, so the roundtable
// registers the exact build itself. The user's own Pi configuration is not touched.
// Requests go to the local Ollama app, which uses the signed-in Ollama Cloud plan.
export default function (pi: any) {
  pi.registerProvider("roundtable-ollama", {
    name: "Ollama Cloud (roundtable)",
    baseUrl: "http://127.0.0.1:11434/v1",
    apiKey: "ollama", // the local app ignores it, but Pi requires a value
    api: "openai-completions",
    models: [{
      type: "chat",
      id: "deepseek-v4.1-flash:1214-cloud",
      name: "DeepSeek V4.1 Flash 1214",
      reasoning: true,
      input: ["text"],
      cost: { input: 0, output: 0, cacheRead: 0, cacheWrite: 0 }, // covered by the plan
      contextWindow: 1048576,
      maxTokens: 65536,
    }],
  });
}
