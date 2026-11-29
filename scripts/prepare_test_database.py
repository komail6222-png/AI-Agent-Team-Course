"""Create a separate disposable MySQL test database, using credentials already in the container."""

import subprocess
from app.config import Settings
from app.sandbox import DockerSandbox

prefix = DockerSandbox(Settings()).cli()
sql = "CREATE DATABASE IF NOT EXISTS agent_team_test; GRANT ALL ON agent_team_test.* TO 'agent_team'@'%';"
command = prefix + [
    "compose",
    "exec",
    "-T",
    "mysql",
    "sh",
    "-c",
    'MYSQL_PWD="$MYSQL_ROOT_PASSWORD" mysql -uroot',
]
result = subprocess.run(command, input=sql, text=True, capture_output=True, timeout=30)
if result.returncode:
    raise SystemExit("Could not create the isolated test database. Check the running Compose MySQL service.")
print("Prepared agent_team_test. Main project data is untouched.")
