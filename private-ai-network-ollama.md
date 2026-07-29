# How to Build a Private AI Network Running Entirely on Ollama

Building a private AI network with Ollama gives you complete control over your
data, eliminates subscription fees, and makes AI models accessible across all
your devices or within an organization. By isolating model execution to a
secure local network or encrypted overlay mesh, your prompts, documents, and
code never touch third-party cloud servers.

This guide walks through the full stack — from a single inference node to a
multi-machine, encrypted, authenticated network with a chat UI and an
OpenAI-compatible API gateway.

## Architectural Layout

A standard private AI network consists of three layers:

1. **Inference Nodes (Ollama Engine):** Host machines (Linux servers, Mac
   Silicon, or workstations with NVIDIA GPUs) running Ollama to process model
   workloads.
2. **Private Network Mesh (Tailscale / WireGuard):** Encrypted peer-to-peer
   tunnels allowing devices to communicate securely without opening public
   router ports.
3. **Gateway & Front-End (Open WebUI / LiteLLM Proxy):** A centralized chat UI
   for users and a unified OpenAI-compatible API gateway for applications,
   scripts, or IDE extensions.

```
┌─────────────┐   ┌─────────────┐   ┌─────────────┐
│  Laptop     │   │  Phone      │   │  Workstation│
│  (client)   │   │  (client)   │   │  (client)   │
└──────┬──────┘   └──────┬──────┘   └──────┬──────┘
       │                 │                 │
       └────────┬────────┴────────┬────────┘
                │  Encrypted mesh  │
                │ (Tailscale/WG)   │
       ┌────────┴────────┐ ┌───────┴────────┐
       │  Gateway node   │ │  Inference node │
       │  Open WebUI     │ │  Ollama engine  │
       │  LiteLLM proxy  │ │  GPU / Mac / CPU│
       └─────────────────┘ └─────────────────┘
```

For a single-machine setup, all three layers can live on one host. The mesh
layer only becomes necessary when you want to reach the models from other
devices securely.

## Prerequisites

- One or more host machines. For usable performance with 7B–8B models, aim for
  a machine with a modern NVIDIA GPU (8 GB+ VRAM), an Apple Silicon Mac (M1 or
  newer, 16 GB+ unified memory), or a CPU-only server with 16 GB+ RAM for
  smaller/quantized models.
- Administrative (root / sudo) access on each host.
- Docker installed on the gateway host (recommended for Open WebUI and
  LiteLLM).
- A [Tailscale](https://tailscale.com) account (free for personal use) **or**
  willingness to configure WireGuard manually.

## Step 1 — Configure the Ollama Inference Node(s)

The inference node is the machine that actually loads and runs the model. Start
here and get a single node working before adding the network and gateway
layers.

### 1.1 Install Ollama

**Linux:**

```bash
curl -fsSL https://ollama.com/install.sh | sh
```

The installer sets up a `systemd` service (`ollama.service`) that starts on
boot.

**macOS:** download the app from [ollama.com/download](https://ollama.com/download)
or install via Homebrew:

```bash
brew install ollama
brew services start ollama
```

**Windows:** download and run the installer from
[ollama.com/download](https://ollama.com/download). Ollama runs as a background
service.

### 1.2 Pull and test a model

Download a model and confirm inference works locally:

```bash
ollama pull llama3.1:8b
ollama run llama3.1:8b "Say hello in one sentence."
```

List what you have installed:

```bash
ollama list
```

Good starting models:

| Model              | Command                     | Approx. size | Good for                       |
| ------------------ | --------------------------- | ------------ | ------------------------------ |
| Llama 3.1 8B       | `ollama pull llama3.1:8b`   | ~4.7 GB      | General chat, balanced quality |
| Qwen 2.5 7B        | `ollama pull qwen2.5:7b`    | ~4.7 GB      | Reasoning, multilingual        |
| Mistral 7B         | `ollama pull mistral`       | ~4.1 GB      | Fast general purpose           |
| Phi-3 Mini         | `ollama pull phi3`          | ~2.3 GB      | Low-VRAM / CPU-only            |
| Nomic Embed        | `ollama pull nomic-embed-text` | ~274 MB   | Embeddings for RAG             |

### 1.3 Expose Ollama to the private network

By default Ollama listens only on `127.0.0.1:11434`, which is unreachable from
other machines. To let the mesh network reach it, bind it to all interfaces by
setting the `OLLAMA_HOST` environment variable.

> **Security note:** Binding to `0.0.0.0` exposes the API on *every* interface
> on the box, and Ollama has **no built-in authentication**. Only do this on a
> machine whose network exposure you control — the whole point of the next step
> (the encrypted mesh) is to make sure the only route to port `11434` is through
> the private tunnel, never the public internet. See
> [Step 4 — Harden the Network](#step-4--harden-the-network).

**Linux (systemd):** create a service override so the setting survives
restarts and upgrades:

```bash
sudo systemctl edit ollama.service
```

Add the following, then save:

```ini
[Service]
Environment="OLLAMA_HOST=0.0.0.0:11434"
# Optional: keep models resident in memory to avoid reload latency
Environment="OLLAMA_KEEP_ALIVE=30m"
# Optional: allow more than one model / request concurrently
Environment="OLLAMA_NUM_PARALLEL=2"
Environment="OLLAMA_MAX_LOADED_MODELS=2"
```

Reload and restart:

```bash
sudo systemctl daemon-reload
sudo systemctl restart ollama
```

**macOS:** set the variable for the launch environment and restart the app:

```bash
launchctl setenv OLLAMA_HOST "0.0.0.0:11434"
# Then quit and reopen the Ollama app (or: brew services restart ollama)
```

**Windows:** add a system environment variable `OLLAMA_HOST` with value
`0.0.0.0:11434` (Settings → System → About → Advanced system settings →
Environment Variables), then restart Ollama from the tray.

### 1.4 Verify the node responds

From the inference node itself, confirm both the native and OpenAI-compatible
endpoints answer:

```bash
# Native API
curl http://localhost:11434/api/generate -d '{
  "model": "llama3.1:8b",
  "prompt": "Why is the sky blue?",
  "stream": false
}'

# OpenAI-compatible API
curl http://localhost:11434/v1/chat/completions -d '{
  "model": "llama3.1:8b",
  "messages": [{"role": "user", "content": "Why is the sky blue?"}]
}'
```

Both should return JSON. The `/v1/*` path is what lets existing OpenAI SDKs and
IDE extensions talk to Ollama with only a base-URL change.

## Step 2 — Build the Private Network Mesh

The mesh layer connects your devices with encrypted, authenticated tunnels so
that clients can reach the inference node without exposing anything to the
public internet or forwarding router ports. Pick **one** of the two options
below. Tailscale is dramatically easier and is recommended for most people;
WireGuard gives you full manual control with no third-party coordination
service.

### Option A — Tailscale (recommended)

Tailscale is a managed overlay network built on WireGuard. It handles key
exchange, NAT traversal, and DNS for you.

1. **Install on every device** (each inference node, the gateway, and every
   client):

   ```bash
   curl -fsSL https://tailscale.com/install.sh | sh   # Linux
   ```

   On macOS/Windows/iOS/Android, install the Tailscale app from the respective
   store.

2. **Authenticate each device** into your *tailnet*:

   ```bash
   sudo tailscale up
   ```

   Follow the browser login. Repeat on every machine so they all join the same
   tailnet.

3. **Find the node's tailnet address.** Each device gets a stable `100.x.y.z`
   address and a MagicDNS name:

   ```bash
   tailscale ip -4          # e.g. 100.101.102.103
   tailscale status         # shows all peers and their MagicDNS names
   ```

   With MagicDNS enabled (on by default), you can reach the inference node by
   name, e.g. `ollama-node`, instead of memorizing an IP.

4. **Test connectivity** from a client device:

   ```bash
   curl http://100.101.102.103:11434/api/tags
   # or, with MagicDNS:
   curl http://ollama-node:11434/api/tags
   ```

   `/api/tags` lists installed models — a quick reachability check.

### Option B — WireGuard (manual)

Use this if you want zero dependence on a third-party coordination service.
Here the inference/gateway host acts as the WireGuard "server" and each client
is a peer.

1. **Install WireGuard** on server and clients:

   ```bash
   sudo apt install wireguard        # Debian/Ubuntu
   ```

2. **Generate keys** on each machine:

   ```bash
   wg genkey | tee privatekey | wg pubkey > publickey
   ```

3. **Configure the server** at `/etc/wireguard/wg0.conf`:

   ```ini
   [Interface]
   Address = 10.100.0.1/24
   ListenPort = 51820
   PrivateKey = <SERVER_PRIVATE_KEY>

   [Peer]
   # A client
   PublicKey = <CLIENT_PUBLIC_KEY>
   AllowedIPs = 10.100.0.2/32
   ```

4. **Configure each client** at `/etc/wireguard/wg0.conf`:

   ```ini
   [Interface]
   Address = 10.100.0.2/24
   PrivateKey = <CLIENT_PRIVATE_KEY>

   [Peer]
   PublicKey = <SERVER_PUBLIC_KEY>
   Endpoint = <SERVER_PUBLIC_IP_OR_DDNS>:51820
   AllowedIPs = 10.100.0.0/24
   PersistentKeepalive = 25
   ```

   > This is the one case where you *do* need a reachable server endpoint —
   > either a public IP with UDP `51820` forwarded, or a dynamic-DNS hostname.
   > Only the WireGuard port is exposed; the Ollama port stays private on
   > `10.100.0.0/24`.

5. **Bring the tunnel up** on both ends:

   ```bash
   sudo wg-quick up wg0
   sudo systemctl enable wg-quick@wg0   # start on boot
   ```

6. **Test** from a client using the server's WireGuard address:

   ```bash
   curl http://10.100.0.1:11434/api/tags
   ```

## Step 3 — Deploy the Gateway & Front-End

Now put a friendly UI and a unified API in front of the inference node. Run
these on whichever host you designated as the gateway (often the same box as
Ollama for a home setup).

### 3.1 Open WebUI — a chat interface for people

[Open WebUI](https://github.com/open-webui/open-webui) is a self-hosted,
ChatGPT-style front end that talks directly to Ollama. Run it with Docker:

```bash
docker run -d \
  --name open-webui \
  -p 3000:8080 \
  -e OLLAMA_BASE_URL=http://ollama-node:11434 \
  -v open-webui:/app/backend/data \
  --restart unless-stopped \
  ghcr.io/open-webui/open-webui:main
```

- Replace `ollama-node` with the inference node's MagicDNS name or tailnet /
  WireGuard IP.
- If Open WebUI runs on the *same* host as Ollama, use
  `http://host.docker.internal:11434` (macOS/Windows) or the host's mesh IP
  (Linux).

Open `http://<gateway-mesh-ip>:3000` in a browser from any device on the mesh.
The **first account you create becomes the administrator**; create it
immediately so no one else can claim it. From there you can add users, pick
models, and start chatting. Documents you upload stay on your own storage
volume (`open-webui:/app/backend/data`).

### 3.2 LiteLLM — one OpenAI-compatible API for apps

While Ollama already exposes a `/v1` endpoint, a
[LiteLLM](https://github.com/BerriAI/litellm) proxy is worth adding when you
want:

- A **single endpoint** that fans out to multiple inference nodes / models.
- **API-key authentication** in front of Ollama (which has none of its own).
- Consistent OpenAI-style model names for IDE extensions and scripts.

Create `litellm-config.yaml`:

```yaml
model_list:
  - model_name: llama3.1
    litellm_params:
      model: ollama/llama3.1:8b
      api_base: http://ollama-node:11434
  - model_name: qwen2.5
    litellm_params:
      model: ollama/qwen2.5:7b
      api_base: http://ollama-node:11434

general_settings:
  master_key: sk-your-strong-secret-key   # required to call the proxy
```

Run it:

```bash
docker run -d \
  --name litellm \
  -p 4000:4000 \
  -v "$(pwd)/litellm-config.yaml:/app/config.yaml" \
  --restart unless-stopped \
  ghcr.io/berriai/litellm:main-latest \
  --config /app/config.yaml
```

Now any OpenAI-compatible client can point at the gateway:

```bash
curl http://<gateway-mesh-ip>:4000/v1/chat/completions \
  -H "Authorization: Bearer sk-your-strong-secret-key" \
  -H "Content-Type: application/json" \
  -d '{
    "model": "llama3.1",
    "messages": [{"role": "user", "content": "Hello from my private network!"}]
  }'
```

### 3.3 Point tools and SDKs at the gateway

Most AI tooling accepts a custom base URL and API key. Set two environment
variables and existing code "just works":

```bash
export OPENAI_API_BASE="http://<gateway-mesh-ip>:4000/v1"
export OPENAI_API_KEY="sk-your-strong-secret-key"
```

```python
from openai import OpenAI

client = OpenAI(
    base_url="http://<gateway-mesh-ip>:4000/v1",
    api_key="sk-your-strong-secret-key",
)

resp = client.chat.completions.create(
    model="llama3.1",
    messages=[{"role": "user", "content": "Summarize this in one line."}],
)
print(resp.choices[0].message.content)
```

The same base URL + key works in many IDE extensions, CLI tools, and
notebooks — all served entirely from your own hardware.

## Step 4 — Harden the Network

The mesh already encrypts traffic, but a few extra steps keep the inference
API from leaking onto interfaces you didn't intend.

1. **Firewall the Ollama port to the mesh only.** Even with
   `OLLAMA_HOST=0.0.0.0`, you can restrict who reaches `11434` at the firewall.
   With Tailscale, allow the tunnel interface and block the rest:

   ```bash
   # Allow only the Tailscale interface to reach Ollama
   sudo ufw allow in on tailscale0 to any port 11434 proto tcp
   sudo ufw deny 11434
   sudo ufw enable
   ```

   For WireGuard, substitute the `wg0` interface / `10.100.0.0/24` subnet.

2. **Prefer binding to the mesh IP** instead of `0.0.0.0` where practical. For
   example, set `OLLAMA_HOST=100.101.102.103:11434` (the node's tailnet
   address) so the API is never offered on the LAN or public NIC at all.

3. **Lock down the tailnet with ACLs.** In the Tailscale admin console, write
   access-control rules so only specific client devices can reach the
   inference node's port — e.g. allow the `dev` group to hit
   `ollama-node:11434` and no one else.

4. **Put authentication in front of Ollama.** Ollama itself has no auth, so
   route external app traffic through the LiteLLM `master_key` (Step 3.2) or an
   authenticating reverse proxy rather than exposing `11434` directly.

5. **Never port-forward `11434` on your router.** If you can `curl` the Ollama
   port from the public internet, so can anyone else. Keep all remote access
   inside the encrypted mesh.

6. **Keep components updated.** Pull new images periodically
   (`docker pull …`) and update Ollama (`curl -fsSL https://ollama.com/install.sh | sh`
   re-runs the installer) to pick up security fixes.

## Step 5 — Scale to Multiple Inference Nodes (Optional)

As demand grows, add more inference nodes and let the gateway spread load
across them:

- Install and configure Ollama on each new node exactly as in Step 1, and join
  each to the same mesh (Step 2).
- In LiteLLM, list the same `model_name` pointing at different `api_base`
  values; LiteLLM will load-balance across them:

  ```yaml
  model_list:
    - model_name: llama3.1
      litellm_params:
        model: ollama/llama3.1:8b
        api_base: http://ollama-node-1:11434
    - model_name: llama3.1
      litellm_params:
        model: ollama/llama3.1:8b
        api_base: http://ollama-node-2:11434
  ```

- Dedicate powerful GPU nodes to large models and cheaper CPU nodes to small
  models or embeddings, exposing each under a distinct `model_name`.

## Troubleshooting

| Symptom                                   | Likely cause & fix                                                                                                   |
| ----------------------------------------- | ------------------------------------------------------------------------------------------------------------------- |
| `curl` to `11434` works locally, not from another device | Ollama still bound to `127.0.0.1`. Set `OLLAMA_HOST=0.0.0.0:11434` and restart (Step 1.3).            |
| Connection refused over the mesh          | Firewall blocking the port, or client not on the tailnet/WireGuard. Check `tailscale status` / `sudo wg`.            |
| Open WebUI shows no models                | Wrong `OLLAMA_BASE_URL`, or use `host.docker.internal` when the container and Ollama share a host.                   |
| Slow first response, fast afterwards      | Model load latency. Set `OLLAMA_KEEP_ALIVE` to keep it resident (Step 1.3).                                          |
| Out-of-memory / model won't load          | Model too large for VRAM/RAM. Use a smaller or more heavily quantized tag (e.g. `llama3.1:8b-instruct-q4_0`).        |
| LiteLLM returns 401                       | Missing or wrong `Authorization: Bearer <master_key>` header.                                                        |

## Summary

You now have a fully private AI stack:

- **Ollama** runs the models on your own hardware (Step 1).
- **Tailscale or WireGuard** connects your devices with encrypted tunnels and
  no public exposure (Step 2).
- **Open WebUI and LiteLLM** provide a chat interface for people and a unified,
  authenticated, OpenAI-compatible API for applications (Step 3).
- **Firewall rules, ACLs, and proxy-level auth** ensure the only path to the
  inference API is through the private mesh (Step 4).

Every prompt, document, and token stays inside infrastructure you control — no
subscriptions, no third-party servers, and full data sovereignty.
