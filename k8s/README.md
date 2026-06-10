# Kubernetes — Kla Konnect API v2

Run the **same container image** as locally, with replicas, health checks, and config from a **single manifest**.

## What’s in `manifest.yaml`

One file (multi-document YAML) defines:

| Section | Purpose |
|--------|---------|
| **Namespace** | `dmmp` |
| **ConfigMap** | Non-secret defaults (`API_PREFIX`, `JWT_ALGORITHM`, etc.) |
| **Secret** | `DB_PASSWORD` (Postgres) + `DATABASE_URL` (must use same password), JWT, mail, … |
| **Postgres** | `postgres:16`, `postgres-pvc` (5Gi RWO), Service `postgres-service:5432`, DB `dmmp_v2` |
| **Deployment** | Rolling update, `ghcr-pull-secret`, probes on `8040` / `/api/v2/` |
| **Service** | ClusterIP **80** → container **8040** |
| **Job** | One-off `alembic upgrade head` — delete the Job before re-applying |

## Quick start

1. **Image** — `manifest.yaml` uses `ghcr.io/mutesasiratimo/dmmp_api_v2:latest`. Pin a digest or tag in Git when you cut a release.

2. **GHCR pull secret** — required in the manifest as written. If the image is **public**, remove the `imagePullSecrets` blocks from the Deployment and Job (or the pods will stay `Pending` until `ghcr-pull-secret` exists).

   For a **private** image:

   ```bash
   kubectl create secret docker-registry ghcr-pull-secret \
     --namespace=dmmp --docker-server=ghcr.io \
     --docker-username=YOUR_GH_USER --docker-password=YOUR_PAT
   ```

   The manifest creates the `dmmp` namespace. If you already applied and see `ImagePullBackOff`, create the secret above; pulls retry automatically, or run `kubectl rollout restart deployment/dmmp-api -n dmmp`.

3. **Edit secrets** in `manifest.yaml` (or replace the Secret document with your own process — Sealed Secrets, ESM, etc.). Never commit real production credentials.

   Set **`DB_PASSWORD`** and paste the **same** password into **`DATABASE_URL`** (`postgresql://dmmp_user:<password>@postgres-service:5432/dmmp_v2`). The bundled Postgres Deployment reads `DB_PASSWORD` from the same Secret.

   For a **managed database** instead of in-cluster Postgres, remove the PVC + Postgres Deployment + Service from the manifest and point `DATABASE_URL` at your host.

   `DATABASE_URL` must use the `postgresql://…` form (asyncpg-friendly; not `postgresql+psycopg2`).

   If the **PVC stays Pending**, your cluster may need a default `StorageClass` or `spec.storageClassName` on the PVC.

4. **Apply**

   ```bash
   kubectl apply -f k8s/manifest.yaml
   ```

   If you don’t want the migrate Job on every apply, split the Job into another file or delete it after it completes (see below).

5. **Migrations** — the Job is included. On a **fresh** database, let the Job finish before relying on the API (pods may restart until `alembic upgrade head` has run). After a successful run:

   ```bash
   kubectl -n dmmp wait --for=condition=complete job/dmmp-api-migrate --timeout=180s
   kubectl -n dmmp logs job/dmmp-api-migrate
   kubectl delete job -n dmmp dmmp-api-migrate
   ```

   Next migration: edit image if needed, `kubectl apply -f k8s/manifest.yaml` again (or apply only the Job YAML).

6. **Smoke test**

   ```bash
   kubectl -n dmmp get pods
   kubectl -n dmmp port-forward svc/dmmp-api 8080:80
   # http://localhost:8080/api/v2/
   ```

## Local Docker (unchanged)

```bash
docker build -t dmmp-api:latest .
```

For a **local** cluster (kind/minikube), load the image and point the Deployment `image` at `dmmp-api:latest` with `imagePullPolicy: Never` — or push to GHCR and keep the manifest as-is.

## Troubleshooting

- **ImagePullBackOff** — wrong tag, or missing `ghcr-pull-secret` / wrong credentials.
- **CrashLoopBackOff** — bad `DATABASE_URL`, missing env, or migrations not applied.
- **Probes failing** — app listens on **8040**; health path **`GET /api/v2/`**.

## Optional Ingress

With an Ingress controller (nginx, traefik, …), apply something like:

```yaml
apiVersion: networking.k8s.io/v1
kind: Ingress
metadata:
  name: dmmp-api
  namespace: dmmp
spec:
  ingressClassName: nginx
  rules:
    - host: api.example.com
      http:
        paths:
          - path: /
            pathType: Prefix
            backend:
              service:
                name: dmmp-api
                port:
                  number: 80
```

## Optional env

Mail, SMS, Zabure, FCM, etc. are read from the environment (see `app/core/config.py`). Add keys to **Secret** / **ConfigMap** and duplicate the `env` / `valueFrom` pattern used for `DATABASE_URL` and `JWT_*`.
