# Installation

You can install Caudal in two ways:

- As a **Home Assistant add-on**. The panel appears in the sidebar and opens through Ingress.
- As a **standalone Docker image**, with its own users, on your computer or on a server.

Both ways have the same data, the same screens and the same access levels. What changes is who
manages the users and how you reach the application. Choose one and follow its section.

> **Distribution.** Caudal 1.0 is published. Add the repository `https://github.com/searotor/caudal` to Home
> Assistant for the add-on, or pull the Docker image `ghcr.io/searotor/caudal`.

## Requirements

- **Add-on**: Home Assistant Core 2026.7.0 or later on Home Assistant OS or Supervised, on `amd64` or `aarch64`. To
  install from a copy of the repository (see the alternative in Option A), also access to the `/addons` folder
  (with the Samba add-on or the SSH add-on).
- **Docker**: Docker Engine with Docker Compose v2 and a modern browser. To build the local image, also
  the Caudal repository.
- A computer with `git` and `uv` if you are going to generate the add-on folder (see the alternative in Option A).
- Free disk space for the database, which grows with your movements and prices.
- You do not need to install Python or Node to use Caudal: the image contains everything.

## Option A. Home Assistant add-on

> Home Assistant 2026.2 renamed add-ons to **apps** («aplicaciones»). Caudal keeps the name *add-on* for its
> package, but the menus in this section are the ones Home Assistant uses now.

### Step 1. Add the Caudal repository

1. In Home Assistant, go to **Settings > Apps > Install app**.
2. Open the **Menu** and choose **Repositories**.
3. Add `https://github.com/searotor/caudal` and confirm.

### Step 2. Install the add-on

1. In **Settings > Apps > Install app**, find **Caudal** and open it.
2. Press **Install**. Home Assistant downloads the image; on slow hardware this takes several minutes.

### Step 3. Set the options

Before you start the add-on, open its **Configuration** tab and fill in the `admins` option with your
Home Assistant user name (see [Add-on options](#add-on-options)). Save the changes.

### Step 4. Start and check the log

1. Press **Start**.
2. Open the **Log** tab. It should show the start without errors. If an error code appears, look it up in
   [Troubleshooting](16-troubleshooting.md#startup-codes).
3. Optional: turn on **Show in sidebar** in the **Info** tab.

### Step 5. Open the panel

Open **Caudal** from the Home Assistant sidebar. It also works from the Home Assistant mobile app. If your
user is in `admins`, you enter as an administrator; if not, you see only the cover page until an
administrator gives you a level (see [Users and levels](02-users-and-levels.md)).

### Alternative: from a copy of the repository

Use it to test changes that are not in the published version. The add-on is built on your own Home Assistant
from a self-contained folder:

1. Open a terminal in a copy of the Caudal repository whose changes are saved in `git`.
2. Run the script with an output folder that does not exist yet or is empty:

   ```
   scripts/make_local_addon.sh /path/to/output/caudal
   ```

3. Check that the folder contains `config.yaml` and `Dockerfile` at its root. The script uses only the files that
   Git tracks, and it refuses to continue if there are unsaved changes (unless you add `--allow-dirty`). Do not copy
   the repository's `addon/` folder as it is: its `config.yaml` points to the published image, and Home Assistant
   would download it instead of building it.
4. Copy the folder to `/addons/caudal` on Home Assistant. You can do it from your computer through the **Samba**
   share (the `addons` folder) or with the **SSH / Terminal** add-on. If your Home Assistant shows that folder as
   `local_apps`, use that one instead.
5. Install it as in Step 2, from the **Local apps** section. If it does not appear, press **Menu** and then
   **Check for updates**.

### Add-on options

| Option | Default | What it does |
| --- | --- | --- |
| `admins` | Empty list | Home Assistant user names that become `admin` in Caudal the first time they enter. With the list empty, nobody is an administrator and everyone sees only the cover page with a notice. Only Home Assistant administrators can change it. |
| `log_level` | `info` | Log detail: `debug`, `info`, `warning` or `error`. Logs never contain amounts, names or file names, at any level. |

After you change an option, restart the add-on: Home Assistant does not do it for you. To remove the
administrator level from a user who is in `admins`, delete their name from the list, save and restart
(see [Users and levels](02-users-and-levels.md#revoking-access)).

### Add-on notes

- It publishes no port. Only the Home Assistant Ingress proxy can reach Caudal; any other connection gets a
  403.
- It needs no certificates: remote access goes through the HTTPS of Home Assistant or Nabu Casa.
- It does not use the Home Assistant API and mounts no system folders.
- MQTT sensors are optional and off by default (see [MQTT sensors](12-mqtt.md)).

## Option B. Standalone Docker

### Step 1. Build the image

With the copy of the repository on your computer, from its root folder:

```
docker build -f docker/Dockerfile --target standalone -t caudal:dev .
```

The image is also published as `ghcr.io/searotor/caudal`. You can pull it instead of building it, with
`docker pull ghcr.io/searotor/caudal:1.0.1`, and then skip this step. Build it yourself to test changes.

### Step 2. Prepare the compose file

1. Copy `docker/compose.example.yaml` from the repository to a `compose.yaml` file in a folder of yours.
2. Change the `image:` line to `caudal:dev`.
3. If you want to use it from your home network, adjust the variables in the next section. With the default
   configuration you can only enter from this same machine.

The example hardens the container: it runs as user `10001`, the file system is read-only except `/data` (your
data) and `/tmp` (in memory), it has no Linux capabilities and it publishes the port only on `127.0.0.1`.

### Step 3. Start

```
docker compose up -d
docker compose ps
```

After a few seconds the container should show as `healthy`.

### Step 4. Create the first administrator

1. Read the first-start token from the log:

   ```
   docker compose logs caudal
   ```

2. Open `http://localhost:8099/setup` on the same machine.
3. Enter the token, the administrator's user name and a password of at least 12 characters.
4. When you finish, you return to the sign-in screen and sign in with that user.

Details of the token are in [First start](#first-start).

### Environment variables

| Variable | Default | What it does |
| --- | --- | --- |
| `CAUDAL_TLS` | `off` | TLS mode: `off`, `proxy`, `cert` or `self-signed` (see below). |
| `CAUDAL_ALLOWED_HOSTS` | `localhost,127.0.0.1` | Names (or IPs) you can reach Caudal with, comma separated. No wildcards. |
| `CAUDAL_TRUSTED_PROXIES` | empty | IPs of the trusted proxies. Required with `proxy`. |
| `CAUDAL_SETUP_TOKEN` | empty | First-start token that you set (24 to 128 alphanumeric characters). |
| `CAUDAL_PORT` | `8099` | Internal port of the application. |
| `CAUDAL_HOST` | `0.0.0.0` | Address the application listens on inside the container. Leave it as it is: the example publishes the port only on the loopback of the host. |
| `CAUDAL_DATA_DIR` | `/data` | Data folder. Do not change it in the example compose file. |

Caudal does not start if the configuration is not valid; the reason appears in the log
(see [Troubleshooting](16-troubleshooting.md#startup-codes)).

### TLS modes

| Mode | When to use it | Behaviour |
| --- | --- | --- |
| `off` (default) | Only on this machine. | Plain HTTP. It only answers requests to `localhost`, `127.0.0.1` or `[::1]`. With any other name it shows a page that explains how to enable TLS, with no login form. |
| `proxy` (recommended on a network) | Access from other devices, behind a proxy with TLS. | Caudal trusts the `https` scheme only if the proxy (listed in `CAUDAL_TRUSTED_PROXIES`) says so with `X-Forwarded-Proto: https`. Otherwise it is treated as `off`. |
| `cert` | You have your own certificate. | Caudal serves TLS 1.2 or later with `/data/tls/cert.pem` and `/data/tls/key.pem` (mode `0600`, owned by user 10001). It does not start if they are missing or invalid. |
| `self-signed` | Local network without a certificate of your own. | On the first start Caudal generates a self-signed certificate in `/data/tls/`, valid for 397 days, with the names in `CAUDAL_ALLOWED_HOSTS`. It writes its SHA-256 fingerprint to the log: compare it in your browser before accepting the exception. |

There is no plain HTTP mode for the local network: the browser would reject the secure session cookie and the
password would travel unencrypted. With `cert` and `self-signed`, Caudal sends HSTS; with `proxy`, the proxy
must send it.

### Reverse proxy

With `CAUDAL_TLS=proxy`, the proxy terminates TLS and forwards to Caudal. Requirements:

- The proxy sends `Host` with the name you use in the browser, and that name is in `CAUDAL_ALLOWED_HOSTS`.
- The proxy sends `X-Forwarded-Proto: https` and `X-Forwarded-For` with the client IP.
- The proxy's IP, as Caudal sees it, is in `CAUDAL_TRUSTED_PROXIES`. If the proxy and Caudal are on the same
  Docker network, that IP is usually the network gateway (for example `172.18.0.1`); check it with
  `docker network inspect`.
- Do not use wildcards in `CAUDAL_ALLOWED_HOSTS` or `CAUDAL_TRUSTED_PROXIES`; Caudal refuses them.

Example nginx configuration with invented names:

```
server {
    listen 443 ssl;
    server_name caudal.example.home;
    # ssl_certificate and ssl_certificate_key: your own files

    location / {
        proxy_pass http://127.0.0.1:8099;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $remote_addr;
        proxy_set_header X-Forwarded-Proto https;
        add_header Strict-Transport-Security "max-age=31536000" always;
    }
}
```

And in the compose file: `CAUDAL_TLS: "proxy"`, `CAUDAL_TRUSTED_PROXIES: "172.18.0.1"` (the IP in your case)
and `CAUDAL_ALLOWED_HOSTS: "caudal.example.home"`.

If you enter through a name that is not in the list, or through a proxy that is not trusted, Caudal rejects the
request or only shows the explanatory page.

## First start

In standalone mode, the first time Caudal starts without users:

1. Caudal writes a **first-start token** to the log (`docker compose logs caudal`). It is single-use, valid for
   24 hours, and replaced on every start while no user exists. Only its fingerprint is stored, so you cannot
   recover it: if it expires, restart the container to get a new one.
2. If you prefer to set it yourself, define `CAUDAL_SETUP_TOKEN` in the compose file (24 to 128 alphanumeric
   characters). With that variable the token does not change between starts, but it still expires 24 hours
   after it was first stored.
3. Open `/setup` on your Caudal address (while there are no users, that is the start page). Enter the token,
   the administrator's user name and a password of at least 12 characters.
4. When you finish, `/setup` stops existing and you return to the sign-in screen.

The add-on has no token: the first access is decided by the `admins` option (see
[Users and levels](02-users-and-levels.md)).

## Check the installation

- In the add-on, the cover page opens from the sidebar. As an administrator, the **Summary** shows no figures
  until you import data.
- In Docker, the container should show as `healthy` in `docker compose ps` after a few seconds.
- If something fails, the reason appears in the log as a short code. The table of codes is in
  [Troubleshooting](16-troubleshooting.md).
- Next step: [First load](03-first-load.md), which explains the initial configuration in order.
