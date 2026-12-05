# Deployment

What is deployable today. Scheduled GitHub Actions jobs (Phase 10) and LinkedIn publishing (Phase 9) are added to this document when they exist.

## Dashboard: run locally

```bash
uv sync
uv run python scripts/check_config.py      # database and LLM must be configured
uv run streamlit run app/dashboard/main.py --server.address 127.0.0.1
```

Set in `.env`:

- `ALLOWED_EMAILS`: the emails allowed to review posts.
- `DASHBOARD_DEV_EMAIL`: **your own email**. Without Google sign-in configured, the dashboard accepts this identity only when the server listens on loopback (`--server.address 127.0.0.1`), which no other machine can reach. Every approval and edit is recorded under this email in the audit trail (`approvals`, `post_versions`, `post_events`), so never use a placeholder.

The theme and toolbar settings live in `.streamlit/config.toml`, which is committed. Secrets never go there.

## Dashboard: sign-in with Google (D-010)

Required wherever the dashboard is reachable by others, for example Streamlit Community Cloud. The repository is public, so the app's URL is public too.

1. In Google Cloud Console, create an OAuth client of type **Web application**. Add the redirect URI `https://<your-app>.streamlit.app/oauth2callback`, or `http://localhost:8501/oauth2callback` for local testing.
2. Add the client to the Streamlit secrets (`.streamlit/secrets.toml` locally, which is git-ignored, or the app's Secrets settings on Community Cloud):

   ```toml
   [auth]
   redirect_uri = "https://<your-app>.streamlit.app/oauth2callback"
   cookie_secret = "<a long random string>"
   client_id = "<client id>"
   client_secret = "<client secret>"
   server_metadata_url = "https://accounts.google.com/.well-known/openid-configuration"
   ```

3. Set `ALLOWED_EMAILS` (and the database and LLM variables from `.env.example`) as secrets too. Do **not** set `DASHBOARD_DEV_EMAIL` on a deployed app.

Access is checked twice: the shell refuses any account not on the allowlist, and every mutating service call (approve, reject, edit, change image, schedule, import) checks the allowlist again.
