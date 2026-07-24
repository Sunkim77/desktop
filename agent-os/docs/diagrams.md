# AgentOS Architecture Diagrams (Mermaid)

## Component architecture

```mermaid
flowchart TB
    subgraph Entrypoints
        API[apps/api · FastAPI]
        WORKER[apps/worker]
        CLI[apps/cli]
    end
    subgraph Kernel[agent_os · Runtime Kernel]
        K[Kernel · lifecycle/checkpoints/retries]
        REG[Graph Registry]
        ROUTER[Model Router]
        TOOLS[Tool Registry + Runner]
        POL[Policy Engine]
        BUD[Budget Governor]
        VER[Verifier]
        APV[Approvals]
        MEM[Memory Services]
        ART[Artifact Service]
        OBS[Observability · events/metrics/traces]
    end
    subgraph Domains[domains · plug-ins]
        RES[Research Graph]
        OPS[Operations Graph]
    end
    subgraph Infra
        PG[(PostgreSQL + pgvector)]
        RD[(Redis)]
        FS[(Artifact Store)]
    end
    API --> K
    WORKER --> K
    CLI --> K
    K --> REG --> Domains
    K --> ROUTER
    K --> TOOLS --> POL
    K --> BUD
    K --> VER
    K --> APV
    K --> MEM
    K --> ART --> FS
    K --> OBS
    K --> PG
    WORKER --> RD
    ROUTER -.default.-> MOCK[Mock Provider]
    ROUTER -.optional.-> EXT[OpenAI/Ollama/vLLM]
```

## Run lifecycle (state machine)

```mermaid
stateDiagram-v2
    [*] --> created
    created --> queued
    created --> running
    queued --> running
    running --> waiting_for_approval
    running --> retrying
    running --> completed
    running --> failed
    running --> cancelled
    waiting_for_approval --> running: approval resolved
    waiting_for_approval --> cancelled
    retrying --> running
    retrying --> failed
    completed --> [*]
    failed --> [*]
    cancelled --> [*]
```

## Graph plug-in lifecycle

```mermaid
flowchart LR
    A[Domain package exports MANIFEST] --> B[Entry point / AGENT_OS_DOMAINS]
    B --> C[GraphRegistry.discover]
    C --> D{Compatible?<br/>runtime/state/checkpoint versions}
    D -- no --> E[Rejected]
    D -- yes --> F[Registered by name+version]
    F --> G[Kernel builds GraphSpec via factory]
    G --> H[Nodes executed one at a time]
```

## Approval pause & resume

```mermaid
sequenceDiagram
    participant C as Client
    participant K as Kernel
    participant DB as PostgreSQL
    participant Op as Operator
    C->>K: create+execute operations run
    K->>K: intake→plan→policy→prepare→approval_gate
    K->>DB: save checkpoint + approval (status=pending)
    K-->>C: status=waiting_for_approval
    Op->>K: POST /approvals/{id}/approve
    K->>DB: approval=approved
    K->>K: resume_run → reconstruct from checkpoint
    K->>K: approval_gate(approved)→execute(idempotent)→verify
    K->>DB: receipt + completed
    K-->>C: status=completed
```

## Tool execution pipeline

```mermaid
flowchart TB
    S[call_tool] --> V[validate input]
    V --> P[policy evaluate]
    P -->|deny| X[PolicyDeniedError]
    P -->|require_approval & not granted| Y[ApprovalRequiredError]
    P -->|allow / granted| PERM[check permissions]
    PERM --> B[budget pre-check]
    B --> ID{idempotent & key seen?}
    ID -->|yes| R[replay prior result]
    ID -->|no| EX[execute w/ timeout]
    EX --> OV[validate output]
    OV --> AC[account budget]
    AC --> PERSIST[persist execution record + events]
    PERSIST --> DONE[return output]
```

## Model routing

```mermaid
flowchart TB
    REQ[ModelRequest] --> CAP[filter by required capabilities]
    CAP --> SENS[filter by data sensitivity<br/>restricted → local providers only]
    SENS --> AVAIL[filter by availability + allowlist]
    AVAIL --> ORDER[fallback order]
    ORDER --> GEN[generate + account tokens/cost/latency]
    GEN -->|provider error| NEXT[try next provider]
    NEXT --> GEN
    GEN --> RESP[ModelResponse + correlation id]
```

## Deployment topology

```mermaid
flowchart TB
    subgraph K8s[Kubernetes namespace: agentos]
        APId[api Deployment x2 + HPA]
        WKd[worker Deployment x2 + HPA]
        MIG[migrate Job]
    end
    APId --> PG[(PostgreSQL + pgvector)]
    WKd --> PG
    WKd --> RD[(Redis)]
    APId --> OTEL[OTel Collector]
    OTEL --> PROM[Prometheus]
    PROM --> GRAF[Grafana]
    MIG --> PG
```
