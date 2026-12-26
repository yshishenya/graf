"""The scheduled task may clean expired records, never revoke active connections."""

from configparser import ConfigParser
from pathlib import Path
from shlex import split

UNITS = Path(__file__).resolve().parents[4] / "infra/systemd"


def test_daily_cleanup_uses_only_the_maintenance_container_under_the_deploy_lock():
    config = ConfigParser(interpolation=None)
    config.read([UNITS / f"graf-agent-access-cleanup.{ext}" for ext in ("service", "timer")])
    assert config["Timer"]["Unit"] == "graf-agent-access-cleanup.service"
    assert config["Timer"]["OnCalendar"] == "*-*-* 03:35:00 UTC"
    assert config["Timer"].getboolean("Persistent")
    assert config["Service"]["Type"] == "oneshot"
    assert split(config["Service"]["ExecStart"]) == [
        "/usr/bin/flock", "--timeout", "600", "/opt/projects/2brain-rec/.git/twobrain-rec-deploy.lock",
        "/usr/bin/docker", "exec", "twobrain-rec-rec-maintenance-1",
        "python", "-m", "twobrain_rec_server.cli.agent_access", "cleanup",
    ]
    assert config["Service"].get("ReadWritePaths") == "/opt/projects/2brain-rec/.git"
    assert config["Service"].get("StandardError") != "null"
