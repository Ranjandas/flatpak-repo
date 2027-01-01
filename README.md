# Ranjandas Flatpak Repository

Self-hosted Flatpak repository served via Cloudflare R2 at [flatpak.ranjandas.me](https://flatpak.ranjandas.me).

## Add the remote

```bash
flatpak remote-add --if-not-exists ranjandas https://flatpak.ranjandas.me/ranjandas.flatpakrepo
```

## Install apps

```bash
flatpak install ranjandas io.github.ranjandas.Offload
```

Updates are picked up automatically by `flatpak update`.

## Publishing from an app repo

Trigger a `repository_dispatch` event with type `publish-flatpak` and a `bundle_url` payload pointing to a `.flatpak` release asset:

```json
{
  "event_type": "publish-flatpak",
  "client_payload": {
    "bundle_url": "https://github.com/Ranjandas/<app>/releases/download/vX.Y.Z/<app>.flatpak"
  }
}
```

The [publish workflow](.github/workflows/publish.yml) imports the bundle into the OSTree repo, signs it with GPG (`8FFC3712598D0967`), updates AppStream metadata and static deltas, and syncs to Cloudflare R2.

## Required secrets

| Secret | Purpose |
| --- | --- |
| `R2_ACCESS_KEY_ID` | Cloudflare R2 API token access key |
| `R2_SECRET_ACCESS_KEY` | Cloudflare R2 API token secret key |
| `R2_ENDPOINT` | R2 S3 endpoint URL |
| `R2_BUCKET` | Target R2 bucket name |
| `FLATPAK_GPG_KEY_ID` | GPG key ID used to sign commits and `summary` |
| `FLATPAK_GPG_PRIVATE_KEY` | Base64-encoded armored GPG private key |
