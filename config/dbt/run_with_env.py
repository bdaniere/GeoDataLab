import os
import sys

from dotenv import dotenv_values

values = dotenv_values("/run/secrets/geodatalab_config")
for name in ("POSTGRES_USER", "POSTGRES_PASSWORD", "POSTGRES_DB"):
    value = values.get(name)
    if not value:
        raise ValueError(f"{name} is missing from the database configuration")
    os.environ[name] = value

os.execvp("dbt", ["dbt", *sys.argv[1:]])
