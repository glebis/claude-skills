// Kimi K3 for the evaluation only; same reason as ../scripts/pi-ollama.ts: Pi would drop the effort level.
export default function (pi: any) {
  pi.registerProvider("eval-ollama", {
    name: "Ollama Cloud (evaluation)",
    baseUrl: "http://127.0.0.1:11434/v1",
    apiKey: "ollama", // the local app ignores it, but Pi requires a value
    api: "openai-completions",
    models: [{
      type: "chat",
      id: "kimi-k3:cloud",
      name: "Kimi K3",
      reasoning: true,
      input: ["text"],
      cost: { input: 0, output: 0, cacheRead: 0, cacheWrite: 0 }, // covered by the plan
      contextWindow: 262144,
      maxTokens: 65536,
    }],
  });
}
