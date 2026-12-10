#!/usr/bin/env bash
# JobScout installer/updater for Debian 13. Run as root: bash /root/jobscout-install.sh (the .bat sends it under that name)
# Needs /root/JobScout-src.zip (the code). Optional /root/jobscout-cv.zip (groups.json + CV PDFs).
# Lives next to WaBotEve without touching it: own user, folders, service and port; no Caddy, no public port.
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
TSIP="$(tailscale ip -4 2>/dev/null | head -1 || true)"
[ -n "$TSIP" ] || { echo "Tailscale has no address on this server. Is it running? (tailscale status)"; exit 1; }
if [ ! -f "$ETC/config.json" ]; then
  printf '{\n  "listen_host": "%s",\n  "listen_port": %s\n}\n' "$TSIP" "$PORT" > "$ETC/config.json"
else
  python3 - "$ETC/config.json" "$TSIP" <<'PY'
import json, sys
p, ip = sys.argv[1], sys.argv[2]
c = json.load(open(p, encoding="utf-8"))
c["listen_host"] = ip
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
After=network-online.target tailscaled.service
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

if command -v ufw >/dev/null; then
  ufw allow in on tailscale0 to any port "$PORT" proto tcp >/dev/null
fi

systemctl daemon-reload
systemctl enable jobscout >/dev/null 2>&1
systemctl restart jobscout
sleep 2
jobscout-cli rescore >/dev/null 2>&1 || true

if ! grep -q '"password_hash": *"pbkdf2' "$ETC/config.json"; then
  echo
  echo "== Website password (typing shows nothing, that's normal)"
  jobscout-cli set-password && systemctl restart jobscout
fi

echo
systemctl is-active jobscout && echo "JobScout is running: http://$TSIP:$PORT  (only over Tailscale)"
echo "Log: journalctl -u jobscout -f     Stats: jobscout-cli stats"
