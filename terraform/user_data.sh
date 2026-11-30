#!/usr/bin/env bash
# Runs once, on first boot of the EC2 instance (cloud-init user_data).
# Installs Docker, then installs the wake-on-demand pieces so that every
# later boot — including a boot after a wake-on-demand start — brings the
# stack up with no SSH needed, and the instance stops itself when idle.
#
# Terraform renders ${idle_minutes} into this file via templatefile().
set -euo pipefail

export DEBIAN_FRONTEND=noninteractive

apt-get update -y
apt-get install -y ca-certificates curl gnupg git awscli cron

install -m 0755 -d /etc/apt/keyrings
curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
chmod a+r /etc/apt/keyrings/docker.asc

echo \
  "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu \
  $(. /etc/os-release && echo "$VERSION_CODENAME") stable" | \
  tee /etc/apt/sources.list.d/docker.list > /dev/null

apt-get update -y
apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin

systemctl enable --now docker
usermod -aG docker ubuntu

# Wake-on-demand: start the stack on every boot.
# The unit file is also kept in the repo at terraform/sales-insight.service
# for reference; it is written here so it exists before the repo is ever
# cloned (deploy.sh clones the repo on first deploy).
cat > /etc/systemd/system/sales-insight.service <<'UNIT'
[Unit]
Description=Sales Insight backend and Caddy (wake-on-demand)
After=docker.service network-online.target
Requires=docker.service
Wants=network-online.target

[Service]
Type=oneshot
User=ubuntu
WorkingDirectory=/home/ubuntu/AI-Sales-Insight
ExecStart=/home/ubuntu/AI-Sales-Insight/scripts/start-on-boot.sh
RemainAfterExit=yes
Restart=no

[Install]
WantedBy=multi-user.target
UNIT

systemctl daemon-reload
systemctl enable sales-insight.service

# Wake-on-demand: stop the instance after ${idle_minutes} minutes idle.
# The script only exists after the repo is cloned; the test -x guard
# keeps cron quiet until then.
mkdir -p /var/log
touch /var/log/idle-stop.log
chown ubuntu:ubuntu /var/log/idle-stop.log
( crontab -u ubuntu -l 2>/dev/null || true; echo "*/5 * * * * IDLE_MINUTES=${idle_minutes} test -x /home/ubuntu/AI-Sales-Insight/scripts/idle-stop.sh && /home/ubuntu/AI-Sales-Insight/scripts/idle-stop.sh >> /var/log/idle-stop.log 2>&1" ) | crontab -u ubuntu -
systemctl enable --now cron
