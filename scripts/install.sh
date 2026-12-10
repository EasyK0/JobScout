#!/usr/bin/env bash
# JobScout installer/updater for Debian 13. Run as root: bash /root/jobscout-install.sh (the .bat sends it under that name)
# Needs /root/JobScout-src.zip (the code). Optional /root/jobscout-cv.zip (groups.json + CV PDFs).
# Lives next to WaBotEve: own user, folders, service and port (127.0.0.1:8790). The website is
# https://<WaBotEve address>/jobs/ through WaBotEve's Caddy, and only WaBotEve panel admins get in.
# Needs the WaBotEve site in public mode (/etc/wabot/panel-domain).
set -euo pipefail

APP=/opt/jobscout
ETC=/etc/jobscout
DATA=/var/lib/jobscout
PORT=8790
SRC=/root/JobScout-src.zip
CVZIP=/root/jobscout-cv.zip

[ "$(id -u)" = 0 ] || { echo "Run as root."; exit 1; }
[ -f "$SRC" ] || { echo "Missing $SRC. Send it first (the .bat does this)."; exit 1; }

echo "== Packages (python3 and unzip only)"
apt-get install -y -qq python3 unzip >/dev/null

id jobscout >/dev/null 2>&1 || useradd --system --home-dir "$DATA" --shell /usr/sbin/nologin jobscout
install -d -o root -g root -m 755 "$APP"
install -d -o jobscout -g jobscout -m 750 "$ETC" "$DATA" "$DATA/cv"

echo "== Code"
TMP="$(mktemp -d)"
unzip -q "$SRC" -d "$TMP"
NEW="$(find "$TMP" -maxdepth 2 -type d -name jobscout -path '*/jobscout' | head -1)"
[ -n "$NEW" ] || { echo "No jobscout/ folder in $SRC"; exit 1; }
rm -rf "$APP/jobscout.new" && cp -r "$NEW" "$APP/jobscout.new"
rm -rf "$APP/jobscout" && mv "$APP/jobscout.new" "$APP/jobscout"
rm -rf "$TMP"

if [ -f "$CVZIP" ]; then
  echo "== CV groups"
  TMP="$(mktemp -d)"
  unzip -q -o "$CVZIP" -d "$TMP"
  find "$TMP" -type f \( -name 'groups.json' -o -name '*.pdf' \) -exec cp {} "$DATA/cv/" \;
  chown -R jobscout:jobscout "$DATA/cv"; chmod 640 "$DATA/cv"/*
  rm -rf "$TMP" "$CVZIP"
fi

echo "== Settings"
DOMAIN="$(cat /etc/wabot/panel-domain 2>/dev/null || true)"
if ! printf '%s' "$DOMAIN" | grep -Eq '^[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+$'; then
  echo "The WaBotEve site is not public (no /etc/wabot/panel-domain). Update WaBotEve first."; exit 1
fi
if [ ! -f "$ETC/config.json" ]; then
  printf '{\n  "listen_host": "127.0.0.1",\n  "listen_port": %s\n}\n' "$PORT" > "$ETC/config.json"
else
  python3 - "$ETC/config.json" <<'PY'
import json, sys
p = sys.argv[1]
c = json.load(open(p, encoding="utf-8"))
c["listen_host"] = "127.0.0.1"
json.dump(c, open(p, "w", encoding="utf-8"), indent=2, ensure_ascii=False)
PY
fi
chown jobscout:jobscout "$ETC/config.json"; chmod 640 "$ETC/config.json"

cat > /usr/local/bin/jobscout-cli <<CLI
#!/bin/sh
# jobscout-cli run|scan-once SOURCE|rescore|set-password|stats   (runs as user jobscout)
cd $APP && exec runuser -u jobscout -- env PYTHONPATH=$APP python3 -m jobscout "\$@"
CLI
chmod 755 /usr/local/bin/jobscout-cli

cat > /etc/systemd/system/jobscout.service <<UNIT
[Unit]
Description=JobScout job finder (scanner + website on Tailscale)
After=network-online.target
Wants=network-online.target

[Service]
User=jobscout
Group=jobscout
WorkingDirectory=$APP
Environment=PYTHONPATH=$APP
Environment=PYTHONUNBUFFERED=1
ExecStart=/usr/bin/python3 -m jobscout run
Restart=on-failure
RestartSec=30
Nice=10
CPUQuota=50%
MemoryMax=300M
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
ReadWritePaths=$DATA $ETC

[Install]
WantedBy=multi-user.target
UNIT

echo "== https://$DOMAIN/jobs/ through Caddy"
install -d -m 755 /etc/caddy/wabot-site.d
cat > /etc/caddy/wabot-site.d/jobscout.caddy <<'CADDY'
# Written by the JobScout installer: JobScout under /jobs/ on the WaBotEve address.
redir /jobs /jobs/
handle_path /jobs/* {
	reverse_proxy 127.0.0.1:8790
}
CADDY
# WaBotEve's installer writes /etc/caddy/Caddyfile; this line inside its site block loads the file above.
if ! grep -qs 'import /etc/caddy/wabot-site.d/\*\.caddy' /etc/caddy/Caddyfile; then
  cp /etc/caddy/Caddyfile /etc/caddy/Caddyfile.before-jobscout
  sed -i "s|^$DOMAIN {\$|$DOMAIN {\n\timport /etc/caddy/wabot-site.d/*.caddy|" /etc/caddy/Caddyfile
fi
if ! grep -qs 'import /etc/caddy/wabot-site.d/\*\.caddy' /etc/caddy/Caddyfile; then
  echo "Warning: could not add JobScout to the Caddy config (WaBotEve site block not found)."
elif caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile >/dev/null 2>&1; then
  systemctl reload caddy 2>/dev/null || systemctl restart caddy
else
  echo "Warning: Caddy config check failed, putting the old one back."
  cp /etc/caddy/Caddyfile.before-jobscout /etc/caddy/Caddyfile
fi
if command -v ufw >/dev/null; then
  ufw delete allow in on tailscale0 to any port "$PORT" proto tcp >/dev/null 2>&1 || true
fi

systemctl daemon-reload
systemctl enable jobscout >/dev/null 2>&1
systemctl restart jobscout
sleep 2
jobscout-cli rescore >/dev/null 2>&1 || true

echo
systemctl is-active jobscout && echo "JobScout is running: https://$DOMAIN/jobs/  (WaBotEve admins only)"
echo "Log: journalctl -u jobscout -f     Stats: jobscout-cli stats"
