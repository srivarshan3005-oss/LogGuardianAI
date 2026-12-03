# Linux/macOS Setup
Install Docker Engine/Desktop and Compose v2, or PostgreSQL 16+, Python 3.12+, and Node 20+. From the release directory run `python3 scripts/generate_env.py`, inspect the generated `.env`, and then `docker compose up --build -d`. Check `docker compose ps` and `curl -i http://localhost:8000/api/health/ready`. If running without Docker, use the README manual installation steps and keep backend/frontend in separate terminal sessions. Production deployment must use HTTPS, a trusted reverse proxy, restricted firewall rules, and non-default secrets.


## Plugin runtime prerequisites (optional)

* Run the API as root or give the service user unprivileged user namespaces (`sysctl kernel.unprivileged_userns_clone=1` /
  `user.max_user_namespaces>0` where applicable; Ubuntu 24.04 additionally restricts them via AppArmor - in that case run in root mode).
* `python3` (the base interpreter must be under `/usr`), `setpriv` is only needed by the verify script's unprivileged pass.
* Check: `cd backend && python scripts/collect_isolation_evidence.py` prints which primitives your host provides.
