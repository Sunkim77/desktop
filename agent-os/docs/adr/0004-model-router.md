# ADR-0004: Provider-neutral model router

## Status
Accepted

## Decision
A single `ModelRouter` owns provider selection using required capabilities,
availability, allowlists, latency class, estimated cost, remaining budget, data
sensitivity, tenant config, and fallback order. Providers implement a common
`ModelProvider` interface. The deterministic mock is default; OpenAI/Ollama/vLLM
are config-gated. Domains never import a provider SDK.

## Consequences
Uniform accounting (tokens, cost, latency, retries, correlation id) and a single
place to enforce data-sensitivity routing and fallbacks.
